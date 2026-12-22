import io

import pytest
from conftest import med, signup
from PIL import Image

from backend import clock, db, guardian
from backend.app import create_app
from backend.schedule import plan


# ── 회원과 보안 ─────────────────────────────────────────
def test_signup_login_logout(app, user, anon):
    assert user.get("/api/me").json["name"] == "김가상"
    assert user.get("/api/me").json["phone"] == "010-****-1111"
    assert anon.get("/api/me").status_code == 401
    assert anon.post("/api/auth/login", json={"phone": "01000001111", "pin": "482915"}).status_code == 200
    assert anon.get("/api/me").status_code == 200
    anon.post("/api/auth/logout")
    assert anon.get("/api/me").status_code == 401


@pytest.mark.parametrize("bad", [{"pin": "1234"}, {"pin": "111111"}, {"pin": "123456"}, {"phone": "123"}, {"name": " "}, {"agree": False}, {"guardian_phone": "02-123"}])
def test_signup_rejects(anon, bad):
    r = anon.post("/api/auth/signup", json={"name": "김가상", "phone": "010-0000-2222", "pin": "482915", "agree": True, **bad})
    assert r.status_code == 400 and r.json["field"] in bad


def test_duplicate_phone(app, user, anon):
    r = anon.post("/api/auth/signup", json={"name": "다른이", "phone": "01000001111", "pin": "482915", "agree": True})
    assert r.status_code == 400


def test_login_lock(app, user, anon, at):
    for _ in range(5):
        assert anon.post("/api/auth/login", json={"phone": "01000001111", "pin": "999999"}).status_code == 401
    assert anon.post("/api/auth/login", json={"phone": "01000001111", "pin": "482915"}).status_code == 429
    at("2026-03-10T10:11:00")
    assert anon.post("/api/auth/login", json={"phone": "01000001111", "pin": "482915"}).status_code == 200


def test_unknown_phone_same_answer(user, anon):
    a = anon.post("/api/auth/login", json={"phone": "01000009999", "pin": "482915"})
    b = anon.post("/api/auth/login", json={"phone": "01000001111", "pin": "000001"})
    assert (a.status_code, a.json) == (b.status_code, b.json)


def test_secrets_are_hashed(cfg, user):
    raw = b"".join(p.read_bytes() for p in cfg.db_path.parent.iterdir())
    assert b"482915" not in raw
    assert user.get_cookie("session").value.encode() not in raw


@pytest.mark.parametrize("method,path", [("get", "/api/medications"), ("post", "/api/medications"), ("get", "/api/today"), ("post", "/api/doses/complete"), ("get", "/api/history"),
                                         ("get", "/api/history/month"), ("post", "/api/ocr"), ("post", "/api/chat"), ("get", "/api/drugs?q=가나"), ("get", "/api/guardian/messages"),
                                         ("patch", "/api/me"), ("delete", "/api/me"), ("get", "/api/reminders")])
def test_login_needed(anon, method, path):
    assert getattr(anon, method)(path, **({} if method == "get" else {"json": {}})).status_code == 401


def test_cross_site_blocked(user):
    assert user.post("/api/medications", json=med(), headers={"Origin": "https://evil.example"}).status_code == 403
    assert user.post("/api/medications", json=med(), headers={"Origin": "http://localhost"}).status_code == 201


def test_users_are_separate(app, user):
    mid = user.post("/api/medications", json=med()).json["ids"][0]
    dose = user.get("/api/today").json["slots"][0]["doses"][0]["id"]
    other = signup(app, "010-0000-3333")
    assert other.get("/api/medications").json["items"] == []
    assert other.get(f"/api/medications/{mid}").status_code == 404
    assert other.put(f"/api/medications/{mid}", json=med()).status_code == 404
    assert other.delete(f"/api/medications/{mid}").status_code == 404
    assert other.post("/api/doses/complete", json={"ids": [dose], "done": True}).json["changed"] == 0
    assert user.get("/api/today").json["done"] == 0


def test_delete_account(user, cfg):
    user.post("/api/medications", json=med())
    assert user.delete("/api/me", json={"pin": "000001"}).status_code == 400
    assert user.delete("/api/me", json={"pin": "482915"}).status_code == 200
    with db.connect(cfg.db_path) as c:
        assert [c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("users", "sessions", "medications", "doses")] == [0] * 4


def test_unknown_path_and_traversal(anon):
    assert anon.get("/api/users").status_code == 404
    assert anon.get("/../backend/config.py").status_code == 404
    assert anon.get("/..%2fREADME.md").status_code == 404


# ── 등록: 확인하지 않은 값은 저장하지 않는다 ─────────────────
@pytest.mark.parametrize("bad,field", [({"confirmed": False}, "confirmed"), ({"confirmed": None}, "confirmed"), ({"name": ""}, "name"), ({"times": None}, "times"), ({"days": None}, "days"),
                                       ({"times": 0}, "times"), ({"times": 5}, "times"), ({"times": 2.5}, "times"), ({"days": 366}, "days"), ({"slots": None}, "slots"),
                                       ({"slots": ["morning"]}, "slots"), ({"slots": ["morning", "morning", "lunch"]}, "slots"), ({"amount": 0}, "amount"), ({"amount": "1"}, "amount"),
                                       ({"start_date": None}, "start_date"), ({"start_date": "2026-02-30"}, "start_date"), ({"start_slot": "bedtime"}, "start_slot"), ({"times": True}, "times")])
def test_missing_or_wrong_values_are_not_filled(user, bad, field):
    r = user.post("/api/medications", json=med(**bad))
    assert (r.status_code, r.json["field"]) == (400, field)
    assert user.get("/api/medications").json["items"] == []


def test_batch_is_all_or_nothing(user):
    r = user.post("/api/medications", json={"items": [med(), med(name="라마바정", days=None)]})
    assert r.status_code == 400 and r.json["index"] == 1
    assert user.get("/api/medications").json["items"] == [] and user.get("/api/today").json["total"] == 0


def test_amount_may_stay_empty(user):
    user.post("/api/medications", json=med(amount=None, unit=None))
    assert user.get("/api/today").json["slots"][0]["doses"][0]["amount"] is None


def test_same_medicine_twice(user):
    assert user.post("/api/medications", json=med()).status_code == 201
    assert user.post("/api/medications", json=med()).status_code == 400
    assert user.post("/api/medications", json=med(start_date="2026-03-20")).status_code == 201


def test_ocr_never_registers(user):
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(buf, "PNG")
    r = user.post("/api/ocr", data={"image": (io.BytesIO(buf.getvalue()), "a.png")})
    assert r.status_code == 200 and r.json["found"] is False
    assert user.get("/api/medications").json["items"] == []


def test_ocr_rejects_bad_files(user):
    assert user.post("/api/ocr", data={}).status_code == 400
    assert user.post("/api/ocr", data={"image": (io.BytesIO(b"hello"), "a.png")}).status_code == 400
    buf = io.BytesIO()
    Image.new("RGB", (200, 200)).save(buf, "BMP")
    assert user.post("/api/ocr", data={"image": (io.BytesIO(buf.getvalue()), "a.jpg")}).status_code == 400
    assert user.post("/api/ocr", data={"image": (io.BytesIO(b"x" * 16 * 1024 * 1024), "a.jpg")}).status_code == 413


# ── 일정과 기록 ─────────────────────────────────────────
def test_plan_counts_and_dates():
    from datetime import date
    p = plan(date(2026, 2, 27), "lunch", ["morning", "lunch", "evening"], 9)
    assert len(p) == 9 and p[0] == ("2026-02-27", "lunch") and p[-1] == ("2026-03-02", "morning")


def test_complete_undo_and_first_time_kept(user, at):
    user.post("/api/medications", json=med())
    r = user.post("/api/doses/complete", json={"slot": "morning", "done": True}).json
    assert r["changed"] == 1 and r["day"]["done"] == 1
    first = r["day"]["slots"][0]["doses"][0]["taken_at"]
    at("2026-03-10T11:00:00")
    r = user.post("/api/doses/complete", json={"slot": "morning", "done": True}).json
    assert r["changed"] == 0 and r["day"]["slots"][0]["doses"][0]["taken_at"] == first
    r = user.post("/api/doses/complete", json={"slot": "morning", "done": False}).json
    assert r["changed"] == 1 and r["day"]["done"] == 0


def test_future_cannot_be_done(user):
    user.post("/api/medications", json=med())
    assert user.post("/api/doses/complete", json={"date": "2026-03-11", "slot": "morning", "done": True}).status_code == 400


def test_early_morning_stays_on_korean_date(user, at):
    """원본 오류: 오전 9시 이전에 기록하면 UTC 날짜 때문에 전날로 저장됐다."""
    user.post("/api/medications", json=med(start_date="2026-03-09", start_slot="morning"))
    at("2026-03-10T00:30:00")
    assert user.get("/api/today").json["date"] == "2026-03-10"
    user.post("/api/doses/complete", json={"slot": "morning", "done": True})
    days = user.get("/api/history/month?year=2026&month=3").json["days"]
    assert days["2026-03-10"]["done"] == 1 and days["2026-03-09"]["done"] == 0


def test_status_words(user, at):
    user.post("/api/medications", json=med())
    st = {s["slot"]: s["doses"][0]["status"] for s in user.get("/api/today").json["slots"]}
    assert st == {"morning": "none", "lunch": "upcoming", "evening": "upcoming"}


def test_edit_keeps_past_records(user, at):
    mid = user.post("/api/medications", json=med()).json["ids"][0]
    user.post("/api/doses/complete", json={"slot": "morning", "done": True})
    at("2026-03-11T10:00:00")
    r = user.put(f"/api/medications/{mid}", json=med(name="바꾼이름정", times=2, slots=["morning", "evening"]))
    assert r.status_code == 200 and r.json["end_date"] == "2026-03-12"
    old = user.get("/api/today?date=2026-03-10").json
    assert [s["slot"] for s in old["slots"]] == ["morning", "lunch", "evening"] and old["done"] == 1 and old["slots"][0]["doses"][0]["name"] == "가나다정500밀리그램"
    assert [s["slot"] for s in user.get("/api/today").json["slots"]] == ["morning", "evening"]


def test_stop_keeps_history(user, at):
    mid = user.post("/api/medications", json=med()).json["ids"][0]
    user.post("/api/doses/complete", json={"slot": "morning", "done": True})
    user.delete(f"/api/medications/{mid}")
    assert user.get("/api/today").json["total"] == 1
    assert user.get("/api/today?date=2026-03-11").json["total"] == 0
    assert user.get("/api/medications").json["items"][0]["state"] == "stopped"


def test_history_range_and_month(user, at):
    user.post("/api/medications", json=med())
    at("2026-03-12T23:59:00")
    r = user.get("/api/history?from=2026-03-01&to=2026-03-31").json
    assert [d["date"] for d in r["days"]] == ["2026-03-12", "2026-03-11", "2026-03-10"]
    assert user.get("/api/history?from=2026-03-31&to=2026-03-01").status_code == 400
    assert user.get("/api/history?from=abc").status_code == 400
    assert user.get("/api/history/month?year=2026&month=13").status_code == 400
    assert user.get("/api/history/month?year=2026&month=2").json["days"] == {}
    assert len(user.get("/api/medications?from=2026-03-12&to=2026-03-20").json["items"]) == 1
    assert user.get("/api/medications?from=2026-03-13").json["items"] == []


def test_records_survive_restart(cfg, user):
    user.post("/api/medications", json=med())
    user.post("/api/doses/complete", json={"slot": "morning", "done": True})
    again = create_app(cfg, object()).test_client()
    assert again.post("/api/auth/login", json={"phone": "01000001111", "pin": "482915"}).status_code == 200
    assert again.get("/api/today").json["done"] == 1


# ── 알림과 보호자 ────────────────────────────────────────
def test_reminders_follow_setting_and_records(user, at):
    user.post("/api/medications", json=med())
    assert user.get("/api/reminders").json == {"on": False, "items": []}
    user.patch("/api/me", json={"reminder": True, "times": {"lunch": "13:00"}})
    items = user.get("/api/reminders").json["items"]
    assert [i["at"][:16] for i in items] == ["2026-03-10T13:00", "2026-03-10T18:30", "2026-03-11T08:00", "2026-03-11T13:00", "2026-03-11T18:30", "2026-03-12T08:00", "2026-03-12T13:00", "2026-03-12T18:30"]
    user.post("/api/doses/complete", json={"slot": "lunch", "done": True})
    assert user.get("/api/reminders").json["items"][0]["slot"] == "evening"
    assert user.patch("/api/me", json={"times": {"lunch": "07:00"}}).status_code == 400
    assert user.patch("/api/me", json={"times": {"lunch": "25:00"}}).status_code == 400


def turn_on(c, **k):
    return c.patch("/api/me", json={"guardian": {"phone": "010-0000-5555", "on": True, "consent": True, **k}})


def test_guardian_needs_consent(user):
    assert user.patch("/api/me", json={"guardian": {"on": True, "consent": True}}).status_code == 400
    assert turn_on(user, consent=False).status_code == 400
    assert user.get("/api/me").json["guardian"]["on"] is False
    assert turn_on(user).json["guardian"]["on"] is True
    r = user.patch("/api/me", json={"guardian": {"phone": "010-0000-6666"}}).json["guardian"]
    assert r["on"] is False and r["consent_at"] is None


def test_guardian_mock_once_per_slot(cfg, user, at):
    def never(*_):
        raise AssertionError("모의 모드에서 실제 발송을 시도했다")
    turn_on(user)
    user.post("/api/medications", json=med())
    assert guardian.check(cfg, at("2026-03-10T13:20:00"), never) == 0  # 점심 12:30 + 60분 전. 동의 전에 지난 아침도 제외
    assert guardian.check(cfg, at("2026-03-10T13:31:00"), never) == 1
    assert guardian.check(cfg, at("2026-03-10T13:40:00"), never) == 0
    m = user.get("/api/guardian/messages").json["items"]
    assert len(m) == 1 and m[0]["mode"] == "mock" and m[0]["to_masked"] == "010-****-5555"
    assert "기록이 아직 없습니다" in m[0]["body"] and "가나다" not in m[0]["body"]


def test_guardian_quiet_when_done_or_off(cfg, user, at):
    user.post("/api/medications", json=med())
    now = at("2026-03-10T14:00:00")
    assert guardian.check(cfg, now) == 0
    at("2026-03-10T10:00:00")
    turn_on(user)
    user.post("/api/doses/complete", json={"slot": "lunch", "done": True})
    assert guardian.check(cfg, at("2026-03-10T14:00:00")) == 0


def test_real_sms_needs_server_and_second_consent(cfg, user, at):
    sent = []
    turn_on(user)
    user.post("/api/medications", json=med())
    assert user.patch("/api/me", json={"guardian": {"real": True, "real_consent": True}}).status_code == 400
    cfg.sms_mode, cfg.solapi_key, cfg.solapi_secret, cfg.sms_sender = "real", "k", "s", "0200000000"
    assert user.patch("/api/me", json={"guardian": {"real": True}}).status_code == 400
    now = at("2026-03-10T14:00:00")
    guardian.check(cfg, now, lambda *a: sent.append(a))
    assert sent == []  # 서버만 켜져 있고 사용자가 따로 동의하지 않았으면 모의 발송
    assert user.patch("/api/me", json={"guardian": {"real": True, "real_consent": True}}).status_code == 200
    guardian.check(cfg, at("2026-03-10T19:31:00"), lambda *a: sent.append(a))
    assert len(sent) == 1 and sent[0][1] == "01000005555"


def test_real_sender_request_shape(cfg):
    cfg.solapi_key, cfg.solapi_secret, cfg.sms_sender = "key", "topsecret", "0200000000"
    seen = {}

    class R:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
    guardian.send_real(cfg, "01000005555", "본문", lambda req, timeout: seen.update(url=req.full_url, h=req.headers, d=req.data) or R())
    assert seen["url"].startswith("https://api.solapi.com/") and "topsecret" not in str(seen["h"]) and b"01000005555" in seen["d"]


# ── 챗봇 ───────────────────────────────────────────────
def say(c, t):
    return c.post("/api/chat", json={"message": t}).json


def test_chat_reads_records(user, at):
    assert "등록한 약이 없습니다" in say(user, "오늘 약 뭐 먹어?")["answer"]
    user.post("/api/medications", json=med())
    assert "아침 오전 8시: 가나다정500밀리그램 1정" in say(user, "오늘 먹을 약 알려줘")["answer"]
    assert "오늘 점심 오후 12시 30분" in say(user, "다음 약은 언제야?")["answer"]
    a = say(user, "아침 약 먹었나?")["answer"]
    assert "기록이 없는 약" in a and "안 드셨다는 뜻은 아닙니다" in a
    user.post("/api/doses/complete", json={"slot": "morning", "done": True})
    assert "완료로 기록한 약: 아침" in say(user, "아침 약 먹었나?")["answer"]
    assert "3월 12일까지 (3일 남음)" in say(user, "며칠 남았어?")["answer"]
    assert "하루 3회 (아침, 점심, 저녁)" in say(user, "가나다정 언제 먹어?")["answer"]
    assert "시험제약" in say(user, "가나다정은 무슨 약이야?")["answer"]


@pytest.mark.parametrize("q", ["술 마셔도 돼?", "약 두 번 먹어도 돼?", "약 끊어도 되나", "부작용이 뭐야", "아침 약을 깜빡했는데 지금 먹어도 돼?", "머리가 아픈데 뭐 먹지", "감기약이랑 같이 먹어도 돼?", "약 좀 추천해줘", "배가 아파"])
def test_chat_refuses_advice(user, q):
    user.post("/api/medications", json=med())
    r = say(user, q)
    assert r["kind"] == "refer" and "약사나 의사" in r["answer"]


def test_chat_urgent(user):
    assert say(user, "약을 너무 많이 먹었어")["kind"] == "urgent"
    assert "119" in say(user, "숨이 차")["answer"]


def test_clock_is_kst():
    assert clock.now().utcoffset().total_seconds() == 9 * 3600
