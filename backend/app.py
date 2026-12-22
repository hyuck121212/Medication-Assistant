"""약을 먹자 API 서버. 실행: python -m backend.app"""
import hashlib
import logging
import os
import re
import secrets
from collections import defaultdict, deque
from datetime import date, timedelta
from functools import wraps

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import chat, clock, db, guardian, schedule
from .config import Config
from .ocr_service import BadImage, OcrService
from .schedule import Invalid

COOKIE = "session"
DUMMY = generate_password_hash("000000")
log = logging.getLogger("app")


def phone_of(v, field="phone") -> str:
    p = re.sub(r"[\s-]", "", str(v or ""))
    if not re.fullmatch(r"01[016789]\d{7,8}", p):
        raise Invalid("휴대전화 번호를 다시 확인해 주세요. 예: 010-1234-5678", field)
    return p


def pin_of(v) -> str:
    p = str(v or "")
    if not re.fullmatch(r"\d{6}", p):
        raise Invalid("비밀번호는 숫자 6자리로 입력해 주세요.", "pin")
    if len(set(p)) == 1 or p in "01234567890" or p in "09876543210":
        raise Invalid("111111이나 123456처럼 쉬운 번호는 쓸 수 없습니다.", "pin")
    return p


def user_dict(u) -> dict:
    return {"name": u["name"], "phone": guardian.mask(u["phone"]), "times": {s: u[s] for s in clock.SLOTS}, "reminder": bool(u["reminder"]),
            "guardian": {"phone": guardian.mask(u["guardian_phone"]) if u["guardian_phone"] else None, "on": bool(u["guardian_on"]), "delay": u["guardian_delay"],
                         "consent_at": u["guardian_consent_at"], "real": bool(u["guardian_real"])}}


def create_app(cfg: Config | None = None, ocr=None) -> Flask:
    cfg, ocr = cfg or Config(), ocr or OcrService()
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = cfg.max_upload_mb * 1024 * 1024
    app.json.ensure_ascii = False
    db.init(cfg.db_path)
    hits: dict = defaultdict(deque)

    def limit(key, n: int, sec: int):
        now, q = clock.now().timestamp(), hits[key]
        while q and q[0] < now - sec:
            q.popleft()
        if len(q) >= n:
            raise Invalid("요청이 너무 많습니다. 잠시 뒤에 다시 시도해 주세요.")
        q.append(now)

    def data() -> dict:
        d = request.get_json(silent=True)
        if not isinstance(d, dict):
            raise Invalid("요청 내용을 읽을 수 없습니다.")
        return d

    def login_required(fn):
        @wraps(fn)
        def inner(*a, **k):
            token = request.cookies.get(COOKIE, "")
            with db.connect(cfg.db_path) as c:
                u = c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?",
                              (hashlib.sha256(token.encode()).hexdigest(), clock.now().isoformat())).fetchone()
            if not u:
                return jsonify(error="다시 로그인해 주세요."), 401
            g.user, g.uid = u, u["id"]
            return fn(*a, **k)
        return inner

    def start_session(c, uid: int, payload: dict, code=200):
        token, exp = secrets.token_urlsafe(32), clock.now() + timedelta(days=cfg.session_days)
        c.execute("DELETE FROM sessions WHERE expires<=?", (clock.now().isoformat(),))
        c.execute("INSERT INTO sessions VALUES(?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), uid, exp.isoformat()))
        r = jsonify(payload)
        r.set_cookie(COOKIE, token, max_age=cfg.session_days * 86400, httponly=True, samesite="Lax", secure=cfg.cookie_secure)
        return r, code

    @app.before_request
    def same_origin():
        """다른 사이트가 사용자의 로그인 상태로 값을 바꾸지 못하게 한다."""
        origin = request.headers.get("Origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin.split("://", 1)[-1] != request.host:
            return jsonify(error="허용하지 않는 접근입니다."), 403

    @app.after_request
    def headers(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
        r.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
                                                "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if request.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.errorhandler(Invalid)
    def invalid(e):
        return jsonify(error=str(e), field=e.field), 400

    @app.errorhandler(HTTPException)
    def http_error(e):
        msg = {404: "찾을 수 없습니다.", 405: "지원하지 않는 요청입니다.", 413: f"사진은 {cfg.max_upload_mb}MB까지 올릴 수 있습니다."}.get(e.code, "요청을 처리하지 못했습니다.")
        return jsonify(error=msg), e.code

    @app.errorhandler(Exception)
    def crash(e):
        log.exception("처리하지 못한 오류 (%s %s)", request.method, request.path)
        return jsonify(error="잠시 문제가 생겼습니다. 다시 시도해 주세요."), 500

    # ── 회원 ────────────────────────────────────────────
    @app.post("/api/auth/signup")
    def signup():
        limit(("signup", request.remote_addr), 10, 3600)
        d = data()
        name = str(d.get("name") or "").strip()
        if not 1 <= len(name) <= 20:
            raise Invalid("이름을 입력해 주세요.", "name")
        phone, pin = phone_of(d.get("phone")), pin_of(d.get("pin"))
        gp = phone_of(d["guardian_phone"], "guardian_phone") if d.get("guardian_phone") else None
        if d.get("agree") is not True:
            raise Invalid("개인정보 이용에 동의해야 가입할 수 있습니다.", "agree")
        with db.connect(cfg.db_path) as c:
            if c.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
                raise Invalid("이미 가입한 번호입니다. 로그인해 주세요.", "phone")
            uid = c.execute("INSERT INTO users(name,phone,pin_hash,guardian_phone,created_at) VALUES(?,?,?,?,?)",
                            (name, phone, generate_password_hash(pin), gp, clock.now().isoformat())).lastrowid
            return start_session(c, uid, user_dict(c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()), 201)

    @app.post("/api/auth/login")
    def login():
        limit(("login", request.remote_addr), 30, 600)
        d, now = data(), clock.now()
        phone, pin = phone_of(d.get("phone")), str(d.get("pin") or "")
        with db.connect(cfg.db_path) as c:
            u = c.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
            if u and u["locked_until"] and u["locked_until"] > now.isoformat():
                return jsonify(error="비밀번호를 여러 번 틀려 잠시 잠겼습니다. 10분 뒤에 다시 시도해 주세요."), 429
            if not check_password_hash(u["pin_hash"] if u else DUMMY, pin) or not u:  # 가입하지 않은 번호도 같은 시간과 문구로 답한다
                if u:
                    n = u["failed"] + 1
                    c.execute("UPDATE users SET failed=?, locked_until=? WHERE id=?", (0, (now + timedelta(minutes=10)).isoformat(), u["id"]) if n >= 5 else (n, None, u["id"]))
                return jsonify(error="전화번호나 비밀번호가 맞지 않습니다."), 401
            c.execute("UPDATE users SET failed=0, locked_until=NULL WHERE id=?", (u["id"],))
            return start_session(c, u["id"], user_dict(u))

    @app.post("/api/auth/logout")
    def logout():
        with db.connect(cfg.db_path) as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(request.cookies.get(COOKIE, "").encode()).hexdigest(),))
        r = jsonify(ok=True)
        r.delete_cookie(COOKIE)
        return r

    @app.get("/api/me")
    @login_required
    def me():
        return jsonify({**user_dict(g.user), "sms_real_available": guardian.real_ready(cfg)})

    @app.patch("/api/me")
    @login_required
    def patch_me():
        d, sets, now = data(), {}, clock.now()
        if "times" in d:
            t = {s: str((d["times"] or {}).get(s, g.user[s])) for s in clock.SLOTS}
            if any(not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v) for v in t.values()):
                raise Invalid("시간을 다시 확인해 주세요.", "times")
            if list(t.values()) != sorted(set(t.values())):
                raise Invalid("아침, 점심, 저녁, 자기 전 순서로 시간을 정해 주세요.", "times")
            sets |= t
        if "reminder" in d:
            sets["reminder"] = int(d["reminder"] is True)
        gd = d.get("guardian")
        if isinstance(gd, dict):
            phone = g.user["guardian_phone"]
            if "phone" in gd:
                new = phone_of(gd["phone"], "guardian_phone") if gd["phone"] else None
                if new != phone:  # 번호가 바뀌면 동의를 새로 받는다
                    sets |= {"guardian_phone": new, "guardian_on": 0, "guardian_consent_at": None, "guardian_real": 0, "guardian_real_consent_at": None}
                phone = new
            if "delay" in gd:
                if gd["delay"] not in (30, 60, 120, 180):
                    raise Invalid("알림 시간을 다시 골라 주세요.", "delay")
                sets["guardian_delay"] = gd["delay"]
            if gd.get("on") is False:
                sets |= {"guardian_on": 0, "guardian_consent_at": None, "guardian_real": 0, "guardian_real_consent_at": None}
            elif gd.get("on") is True:
                if not phone:
                    raise Invalid("보호자 전화번호를 먼저 입력해 주세요.", "guardian_phone")
                if gd.get("consent") is not True:
                    raise Invalid("보호자에게 복용 기록을 알리는 데 동의해야 켤 수 있습니다.", "consent")
                sets |= {"guardian_on": 1, "guardian_consent_at": now.isoformat()}
            if gd.get("real") is False:
                sets |= {"guardian_real": 0, "guardian_real_consent_at": None}
            elif gd.get("real") is True:
                if not guardian.real_ready(cfg):
                    raise Invalid("이 서버는 모의 발송만 지원합니다.", "real")
                if gd.get("real_consent") is not True or not sets.get("guardian_on", g.user["guardian_on"]):
                    raise Invalid("실제 문자 발송에 따로 동의해야 켤 수 있습니다.", "real_consent")
                sets |= {"guardian_real": 1, "guardian_real_consent_at": now.isoformat()}
        with db.connect(cfg.db_path) as c:
            if sets:
                c.execute(f"UPDATE users SET {','.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), g.uid))
            u = c.execute("SELECT * FROM users WHERE id=?", (g.uid,)).fetchone()
        return jsonify({**user_dict(u), "sms_real_available": guardian.real_ready(cfg)})

    @app.delete("/api/me")
    @login_required
    def delete_me():
        limit(("delete", g.uid), 5, 600)
        if not check_password_hash(g.user["pin_hash"], str(data().get("pin") or "")):
            raise Invalid("비밀번호가 맞지 않습니다.", "pin")
        with db.connect(cfg.db_path) as c:
            c.execute("DELETE FROM users WHERE id=?", (g.uid,))
        r = jsonify(ok=True)
        r.delete_cookie(COOKIE)
        return r

    # ── 약봉투 판독과 의약품 검색 ──────────────────────────
    @app.post("/api/ocr")
    @login_required
    def read_bag():
        """읽은 결과만 돌려준다. 이 요청으로는 어떤 약도 등록되지 않는다."""
        limit(("ocr", g.uid), 20, 600)
        f = request.files.get("image") or request.files.get("file")
        if not f:
            raise Invalid("사진을 골라 주세요.", "image")
        try:
            return jsonify(ocr.read(f.read()))
        except BadImage as e:
            raise Invalid(str(e), "image") from None

    @app.get("/api/drugs")
    @login_required
    def drugs():
        limit(("drugs", g.uid), 120, 60)
        q = request.args.get("q", "").strip()[:60]
        return jsonify(items=ocr.drugs.search(q, 8, 0.4) if len(q) >= 2 else [])

    # ── 약과 일정 ────────────────────────────────────────
    @app.get("/api/medications")
    @login_required
    def med_list():
        with db.connect(cfg.db_path) as c:
            rows = [schedule.med_dict(r) for r in c.execute("SELECT * FROM medications WHERE user_id=? ORDER BY start_date DESC, id DESC", (g.uid,))]
        today = clock.now().date().isoformat()
        a, b = request.args.get("from"), request.args.get("to")
        if a or b:
            lo, hi = schedule.parse_date(a or "1900-01-01").isoformat(), schedule.parse_date(b or "2999-12-31").isoformat()
            rows = [m for m in rows if m["start_date"] <= hi and m["end_date"] >= lo]
        for m in rows:
            m["state"] = "stopped" if m["stopped_at"] else "ended" if m["end_date"] < today else "waiting" if m["start_date"] > today else "active"
        return jsonify(items=rows)

    @app.post("/api/medications")
    @login_required
    def med_add():
        d, now = data(), clock.now()
        items = d["items"] if isinstance(d.get("items"), list) else [d]
        if not 1 <= len(items) <= 30:
            raise Invalid("등록할 약을 확인해 주세요.")
        ids = []
        with db.connect(cfg.db_path) as c:  # 하나라도 잘못되면 모두 등록하지 않는다
            for i, m in enumerate(items):
                try:
                    ids.append(schedule.add(c, g.uid, schedule.validate(m, now.date()), now))
                except Invalid as e:
                    c.rollback()
                    return jsonify(error=str(e), field=e.field, index=i), 400
        return jsonify(ids=ids), 201

    def own(c, mid):
        return c.execute("SELECT * FROM medications WHERE id=? AND user_id=?", (mid, g.uid)).fetchone()

    @app.get("/api/medications/<int:mid>")
    @login_required
    def med_get(mid):
        with db.connect(cfg.db_path) as c:
            r = own(c, mid)
        return jsonify(schedule.med_dict(r)) if r else (jsonify(error="약을 찾을 수 없습니다."), 404)

    @app.put("/api/medications/<int:mid>")
    @login_required
    def med_put(mid):
        now = clock.now()
        with db.connect(cfg.db_path) as c:
            r = own(c, mid)
            if not r or r["stopped_at"]:
                return jsonify(error="약을 찾을 수 없습니다."), 404
            schedule.update(c, g.uid, mid, schedule.validate(data(), now.date()), now)
            return jsonify(schedule.med_dict(own(c, mid)))

    @app.delete("/api/medications/<int:mid>")
    @login_required
    def med_delete(mid):
        with db.connect(cfg.db_path) as c:
            if not own(c, mid):
                return jsonify(error="약을 찾을 수 없습니다."), 404
            schedule.stop(c, g.uid, mid, clock.now())
        return jsonify(ok=True)

    @app.get("/api/medications/today")
    @app.get("/api/today")
    @login_required
    def today():
        d = schedule.parse_date(request.args.get("date") or clock.now().date().isoformat())
        with db.connect(cfg.db_path) as c:
            return jsonify(schedule.day(c, g.uid, d.isoformat(), clock.now()))

    @app.post("/api/doses/complete")
    @login_required
    def complete():
        d = data()
        slot, ids = d.get("slot"), d.get("ids")
        if slot is not None and slot not in clock.SLOTS:
            raise Invalid("복용 시간을 골라 주세요.", "slot")
        if ids is not None and (not isinstance(ids, list) or not ids or len(ids) > 100 or any(type(i) is not int for i in ids)):
            raise Invalid("약을 골라 주세요.", "ids")
        if slot is None and ids is None:
            raise Invalid("기록할 약을 골라 주세요.")
        if not isinstance(d.get("done"), bool):
            raise Invalid("완료 여부를 확인해 주세요.", "done")
        with db.connect(cfg.db_path) as c:
            n = schedule.mark(c, g.uid, str(d.get("date") or clock.now().date().isoformat()), slot, ids, d["done"], clock.now())
            return jsonify(changed=n, day=schedule.day(c, g.uid, d.get("date") or clock.now().date().isoformat(), clock.now()))

    @app.get("/api/history")
    @login_required
    def history():
        now = clock.now()
        b = schedule.parse_date(request.args.get("to") or now.date().isoformat(), "to")
        a = schedule.parse_date(request.args.get("from") or (b - timedelta(days=6)).isoformat(), "from")
        if a > b:
            raise Invalid("시작 날짜가 끝 날짜보다 늦습니다.", "from")
        if (b - a).days > 366:
            raise Invalid("한 번에 1년까지 볼 수 있습니다.", "from")
        with db.connect(cfg.db_path) as c:
            return jsonify({"from": a.isoformat(), "to": b.isoformat(), "days": schedule.history(c, g.uid, a.isoformat(), b.isoformat(), now)})

    @app.get("/api/history/month")
    @login_required
    def month():
        now = clock.now()
        try:
            y, m = int(request.args.get("year", now.year)), int(request.args.get("month", now.month))
            date(y, m, 1)
        except ValueError:
            raise Invalid("연도와 월을 다시 확인해 주세요.") from None
        with db.connect(cfg.db_path) as c:
            return jsonify(year=y, month=m, days=schedule.month(c, g.uid, y, m, now))

    @app.get("/api/reminders")
    @login_required
    def reminders():
        """앞으로 2주 안에 알릴 시간대. 이미 완료한 시간대는 빠진다."""
        now, out = clock.now(), []
        if g.user["reminder"]:
            with db.connect(cfg.db_path) as c:
                for i in range(14):
                    d = (now.date() + timedelta(days=i)).isoformat()
                    for s in schedule.day(c, g.uid, d, now)["slots"]:
                        n = sum(x["status"] == "upcoming" for x in s["doses"])
                        if n:
                            out.append({"id": f"{d}-{s['slot']}", "at": f"{d}T{s['time']}:00+09:00", "slot": s["slot"], "label": s["label"], "count": n})
        return jsonify(on=bool(g.user["reminder"]), items=out)

    @app.get("/api/guardian/messages")
    @login_required
    def messages():
        with db.connect(cfg.db_path) as c:
            rows = c.execute("SELECT id,date,slot,to_masked,body,mode,status,created_at FROM guardian_messages WHERE user_id=? ORDER BY id DESC LIMIT 50", (g.uid,)).fetchall()
        return jsonify(items=[dict(r) for r in rows])

    @app.post("/api/chat")
    @login_required
    def ask():
        limit(("chat", g.uid), 60, 60)
        q = str(data().get("message") or "").strip()
        if not 1 <= len(q) <= 300:
            raise Invalid("궁금한 내용을 300자 안으로 적어 주세요.", "message")
        with db.connect(cfg.db_path) as c:
            return jsonify(chat.answer(c, g.uid, q, clock.now(), ocr.drugs))

    @app.get("/api/health")
    def health():
        return jsonify(ok=True, time=clock.now().isoformat())

    # ── 화면 ─────────────────────────────────────────────
    @app.get("/")
    def index():
        return send_from_directory(cfg.frontend, "index.html")

    @app.get("/<path:name>")
    def files(name):
        r = send_from_directory(cfg.frontend, name)
        r.headers["Cache-Control"] = "no-cache"
        return r

    app.extensions["cfg"], app.extensions["ocr"] = cfg, ocr
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    app = create_app()
    cfg, ocr = app.extensions["cfg"], app.extensions["ocr"]
    if cfg.guardian_worker:
        guardian.start_worker(cfg)
    host, port = os.getenv("HOST", "127.0.0.1"), int(os.getenv("PORT", "5001"))
    print("인식 모델을 읽는 중입니다…", flush=True)
    ocr.warm()
    print(f"http://{host}:{port} 에서 실행 중 (보호자 문자: {'실제 발송 가능' if guardian.real_ready(cfg) else '모의 발송'})", flush=True)
    from waitress import serve
    serve(app, host=host, port=port, threads=8, ident=None)


if __name__ == "__main__":
    main()
