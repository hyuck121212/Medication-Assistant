"""확인을 마친 약으로 복용 일정을 만들고 기록을 다룬다."""
import json
import re
from datetime import date, datetime, timedelta

from . import clock
from .clock import SLOTS


class Invalid(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 입력 오류."""

    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.field = field


def parse_date(v, field="date") -> date:
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):
            raise ValueError
        return date.fromisoformat(v)
    except (ValueError, TypeError):
        raise Invalid("날짜를 다시 확인해 주세요.", field) from None


def _int(v, lo, hi, field, msg):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or not lo <= v <= hi:
        raise Invalid(msg, field)
    return int(v)


def validate(m: dict, today: date) -> dict:
    """빠진 값은 채우지 않고 오류로 돌려보낸다. 사용자가 직접 확인했다는 표시도 필요하다."""
    if not isinstance(m, dict):
        raise Invalid("약 정보를 다시 확인해 주세요.")
    if m.get("confirmed") is not True:
        raise Invalid("약봉투와 비교해 확인한 약만 등록할 수 있습니다.", "confirmed")
    name = str(m.get("name") or "").strip()
    if not name or len(name) > 100:
        raise Invalid("약 이름을 입력해 주세요.", "name")
    times = _int(m.get("times"), 1, 4, "times", "하루 복용 횟수를 1~4회로 입력해 주세요.")
    days = _int(m.get("days"), 1, 365, "days", "복용 기간을 1~365일로 입력해 주세요.")
    slots = m.get("slots")
    if not isinstance(slots, list) or any(s not in SLOTS for s in slots) or len(set(slots)) != len(slots):
        raise Invalid("복용 시간을 골라 주세요.", "slots")
    if len(slots) != times:
        raise Invalid(f"하루 {times}회이므로 복용 시간을 {times}개 골라 주세요.", "slots")
    slots = [s for s in SLOTS if s in slots]
    amount, unit = m.get("amount"), str(m.get("unit") or "").strip() or None
    if amount is not None:  # 약봉투에 1회량이 없으면 비워 둘 수 있다
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 < amount <= 1000:
            raise Invalid("1회 복용량을 다시 확인해 주세요.", "amount")
        amount = float(amount)
    if unit and len(unit) > 10:
        raise Invalid("단위를 다시 확인해 주세요.", "unit")
    start = parse_date(m.get("start_date"), "start_date")
    if not today - timedelta(days=365) <= start <= today + timedelta(days=365):
        raise Invalid("시작 날짜를 다시 확인해 주세요.", "start_date")
    start_slot = m.get("start_slot") or slots[0]
    if start_slot not in slots:
        raise Invalid("첫 복용 시간을 골라 주세요.", "start_slot")
    meal = m.get("meal") or None
    if meal not in (None, "before", "after"):
        raise Invalid("식전·식후를 다시 골라 주세요.", "meal")
    memo = str(m.get("memo") or "").strip()[:200] or None
    return {"name": name, "times": times, "days": days, "slots": slots, "amount": amount, "unit": unit, "start_date": start.isoformat(),
            "start_slot": start_slot, "meal": meal, "memo": memo, "item_code": str(m.get("item_code") or "")[:20] or None,
            "source": "ocr" if m.get("source") == "ocr" else "manual"}


def plan(start: date, start_slot: str, slots: list[str], total: int) -> list[tuple[str, str]]:
    """첫 복용부터 정확히 total번(횟수×일수)의 (날짜, 시간대)를 만든다."""
    out, d = [], start
    todo = slots[slots.index(start_slot):]
    while len(out) < total:
        out += [(d.isoformat(), s) for s in todo]
        d, todo = d + timedelta(days=1), slots
    return out[:total]


FIELDS = ("name", "amount", "unit", "times", "days", "slots", "start_date", "start_slot", "meal", "memo", "item_code", "source")


def _vals(m):
    return [json.dumps(m[k]) if k == "slots" else m[k] for k in FIELDS]


def _fill(c, uid, mid, m):
    for d, s in plan(date.fromisoformat(m["start_date"]), m["start_slot"], m["slots"], m["times"] * m["days"]):
        c.execute("INSERT OR IGNORE INTO doses(user_id,med_id,date,slot,name,amount,unit) VALUES(?,?,?,?,?,?,?)", (uid, mid, d, s, m["name"], m["amount"], m["unit"]))


def add(c, uid: int, m: dict, now: datetime) -> int:
    same = c.execute("SELECT 1 FROM medications WHERE user_id=? AND name=? AND start_date=? AND stopped_at IS NULL", (uid, m["name"], m["start_date"])).fetchone()
    if same:
        raise Invalid(f"‘{m['name']}’은(는) 같은 시작일로 이미 등록되어 있습니다.", "name")
    mid = c.execute(f"INSERT INTO medications(user_id,{','.join(FIELDS)},confirmed_at) VALUES(?{',?' * len(FIELDS)},?)", (uid, *_vals(m), now.isoformat())).lastrowid
    _fill(c, uid, mid, m)
    return mid


def update(c, uid: int, mid: int, m: dict, now: datetime) -> None:
    """이미 복용한 기록과 지난 날짜의 기록은 그대로 두고, 오늘 이후 아직 기록하지 않은 일정만 다시 만든다."""
    today = now.date().isoformat()
    c.execute(f"UPDATE medications SET {','.join(f'{k}=?' for k in FIELDS)}, confirmed_at=? WHERE id=? AND user_id=?", (*_vals(m), now.isoformat(), mid, uid))
    c.execute("DELETE FROM doses WHERE med_id=? AND taken_at IS NULL AND date>=?", (mid, today))
    for d, s in plan(date.fromisoformat(m["start_date"]), m["start_slot"], m["slots"], m["times"] * m["days"]):
        if d >= today:
            c.execute("INSERT OR IGNORE INTO doses(user_id,med_id,date,slot,name,amount,unit) VALUES(?,?,?,?,?,?,?)", (uid, mid, d, s, m["name"], m["amount"], m["unit"]))


def stop(c, uid: int, mid: int, now: datetime) -> None:
    """목록에서 빼고 남은 일정을 지운다. 지난 기록은 남긴다."""
    today, t = now.date().isoformat(), slot_times(c, uid)
    c.execute("UPDATE medications SET stopped_at=? WHERE id=? AND user_id=?", (now.isoformat(), mid, uid))
    for r in c.execute("SELECT id,date,slot FROM doses WHERE med_id=? AND taken_at IS NULL AND date>=?", (mid, today)).fetchall():
        if r["date"] > today or t[r["slot"]] > now.strftime("%H:%M"):
            c.execute("DELETE FROM doses WHERE id=?", (r["id"],))


def slot_times(c, uid: int) -> dict:
    r = c.execute("SELECT morning,lunch,evening,bedtime FROM users WHERE id=?", (uid,)).fetchone()
    return {s: r[s] for s in SLOTS}


def med_dict(r) -> dict:
    d = {k: r[k] for k in ("id", *FIELDS, "confirmed_at", "stopped_at")}
    d["slots"] = json.loads(d["slots"])
    d["end_date"] = plan(date.fromisoformat(d["start_date"]), d["start_slot"], d["slots"], d["times"] * d["days"])[-1][0]
    return d


def status(r, now: datetime, times: dict) -> str:
    """done: 완료 기록 있음 / upcoming: 아직 시간 전 / none: 시간이 지났지만 기록 없음(먹지 않았다는 뜻은 아님)"""
    if r["taken_at"]:
        return "done"
    return "none" if f"{r['date']} {times[r['slot']]}" <= now.strftime("%Y-%m-%d %H:%M") else "upcoming"


def day(c, uid: int, d: str, now: datetime) -> dict:
    t = slot_times(c, uid)
    rows = c.execute("SELECT d.*, m.meal, m.memo FROM doses d JOIN medications m ON m.id=d.med_id WHERE d.user_id=? AND d.date=? ORDER BY d.name", (uid, d)).fetchall()
    slots = []
    for s in SLOTS:
        items = [{"id": r["id"], "med_id": r["med_id"], "name": r["name"], "amount": r["amount"], "unit": r["unit"], "meal": r["meal"], "memo": r["memo"],
                  "taken_at": r["taken_at"], "status": status(r, now, t)} for r in rows if r["slot"] == s]
        if items:
            slots.append({"slot": s, "label": clock.SLOT_KO[s], "time": t[s], "doses": items, "done": sum(1 for i in items if i["taken_at"]), "total": len(items)})
    return {"date": d, "slots": slots, "done": sum(s["done"] for s in slots), "total": sum(s["total"] for s in slots)}


def mark(c, uid: int, d: str, slot: str | None, ids: list[int] | None, done: bool, now: datetime) -> int:
    if parse_date(d) > now.date():
        raise Invalid("아직 오지 않은 날짜는 기록할 수 없습니다.", "date")
    q, p = "UPDATE doses SET taken_at=? WHERE user_id=? AND date=?", [now.isoformat() if done else None, uid, d]
    if slot:
        q, p = q + " AND slot=?", [*p, slot]
    if ids is not None:
        q, p = q + f" AND id IN ({','.join('?' * len(ids))})", [*p, *ids]
    q += " AND taken_at IS NULL" if done else " AND taken_at IS NOT NULL"  # 처음 기록한 시각을 덮어쓰지 않는다
    return c.execute(q, p).rowcount


def history(c, uid: int, a: str, b: str, now: datetime) -> list[dict]:
    days = [r["date"] for r in c.execute("SELECT DISTINCT date FROM doses WHERE user_id=? AND date BETWEEN ? AND ? ORDER BY date DESC", (uid, a, b))]
    return [day(c, uid, d, now) for d in days]


def month(c, uid: int, y: int, m: int, now: datetime) -> dict:
    t, out = slot_times(c, uid), {}
    for r in c.execute("SELECT date,slot,taken_at FROM doses WHERE user_id=? AND date LIKE ?", (uid, f"{y:04d}-{m:02d}-%")):
        e = out.setdefault(r["date"], {"done": 0, "total": 0, "none": 0})
        e["total"] += 1
        e["done"] += r["taken_at"] is not None
        e["none"] += status(r, now, t) == "none"
    for e in out.values():
        e["state"] = "all" if e["done"] == e["total"] else "some" if e["done"] else "none" if e["none"] else "upcoming"
    return out
