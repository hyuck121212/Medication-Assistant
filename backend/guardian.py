"""보호자 알림. 기본은 모의 발송이며 화면의 기록함에만 남는다.

실제 문자는 (1) 서버의 SMS_MODE=real 과 발송 업체 키, (2) 사용자가 화면에서 따로 켠 실제 발송 동의가 모두 있을 때만 나간다.
"""
import hashlib
import hmac
import json
import logging
import secrets
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

from . import clock, db, schedule

log = logging.getLogger("guardian")


def mask(phone: str) -> str:
    return f"{phone[:3]}-****-{phone[-4:]}" if len(phone) >= 10 else "****"


def body(name: str, d: str, slot: str) -> str:
    _, m, day = d.split("-")
    return f"[약을 먹자] {name}님의 {int(m)}월 {int(day)}일 {clock.SLOT_KO[slot]} 약 복용 기록이 아직 없습니다. 기록을 깜빡했을 수도 있으니 한번 확인해 주세요."


def send_real(cfg, to: str, text: str, urlopen=urllib.request.urlopen) -> None:
    """솔라피 단건 발송. 실제 발송 시험은 하지 않았다(가짜 응답으로만 확인)."""
    date, salt = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), secrets.token_hex(16)
    sign = hmac.new(cfg.solapi_secret.encode(), (date + salt).encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request("https://api.solapi.com/messages/v4/send", json.dumps({"message": {"to": to, "from": cfg.sms_sender, "text": text}}).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"HMAC-SHA256 apiKey={cfg.solapi_key}, date={date}, salt={salt}, signature={sign}"})
    with urlopen(req, timeout=10) as r:
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status}")


def real_ready(cfg) -> bool:
    return cfg.sms_mode == "real" and bool(cfg.solapi_key and cfg.solapi_secret and cfg.sms_sender)


def check(cfg, now: datetime | None = None, sender=send_real) -> int:
    """기록이 없는 시간대를 찾아 시간대마다 한 번만 알림을 남긴다."""
    now, n = now or clock.now(), 0
    with db.connect(cfg.db_path) as c:
        users = c.execute("SELECT * FROM users WHERE guardian_on=1 AND guardian_consent_at IS NOT NULL AND guardian_phone IS NOT NULL").fetchall()
    for u in users:
        with db.connect(cfg.db_path) as c:
            rows = c.execute("SELECT date,slot,count(*) n FROM doses WHERE user_id=? AND taken_at IS NULL AND date BETWEEN ? AND ? GROUP BY date,slot",
                             (u["id"], (now.date() - timedelta(days=1)).isoformat(), now.date().isoformat())).fetchall()
        for r in rows:
            due = datetime.fromisoformat(f"{r['date']}T{u[r['slot']]}").replace(tzinfo=clock.KST)
            sent_from = max(due + timedelta(minutes=u["guardian_delay"]), datetime.fromisoformat(u["guardian_consent_at"]))
            if due < datetime.fromisoformat(u["guardian_consent_at"]) or not sent_from <= now <= due + timedelta(hours=12):
                continue  # 동의하기 전의 일정과 너무 오래된 일정은 알리지 않는다
            real = bool(real_ready(cfg) and u["guardian_real"] and u["guardian_real_consent_at"])
            text = body(u["name"], r["date"], r["slot"])
            with db.connect(cfg.db_path) as c:  # 먼저 자리를 잡아 두 번 보내지 않게 한다
                cur = c.execute("INSERT OR IGNORE INTO guardian_messages(user_id,date,slot,to_masked,body,mode,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                                (u["id"], r["date"], r["slot"], mask(u["guardian_phone"]), text, "real" if real else "mock", "sending" if real else "simulated", now.isoformat()))
                if not cur.rowcount:
                    continue
                mid = cur.lastrowid
            n += 1
            if real:
                try:
                    sender(cfg, u["guardian_phone"], text)
                    state = "sent"
                except Exception as e:  # noqa: BLE001 - 발송 실패가 앱 전체를 멈추면 안 된다
                    log.warning("문자 발송 실패: %s", type(e).__name__)
                    state = "failed"
                with db.connect(cfg.db_path) as c:
                    c.execute("UPDATE guardian_messages SET status=? WHERE id=?", (state, mid))
    return n


def start_worker(cfg, every: float = 60) -> threading.Event:
    stop = threading.Event()

    def loop():
        while not stop.wait(every):
            try:
                check(cfg)
            except Exception:  # noqa: BLE001
                log.exception("보호자 알림 확인 실패")
    threading.Thread(target=loop, daemon=True, name="guardian").start()
    return stop
