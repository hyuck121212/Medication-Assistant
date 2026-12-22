"""등록된 기록과 의약품 목록만 읽어 답하는 도우미. 문장을 지어내는 생성 모델은 쓰지 않는다."""
import re
from datetime import timedelta

from . import clock, schedule
from .clock import SLOT_KO

ADVICE = re.compile(r"부작용|같이\s*먹|함께\s*먹|섞어|술|음주|끊|그만\s*먹|안\s*먹어도|중단|줄여|늘려|두\s*(번|배|알)\s*먹|한꺼번에|몰아|까먹|깜빡|잊|거르|걸렀|빼먹|"
                    r"임신|수유|아파|아프|아픈|아플|아픔|통증|쑤시|저리|어지|두통|열이|토할|구토|발진|가려|효과.*없|바꿔|대신|추천|먹어도|괜찮|상호작용|과다|많이\s*먹")
URGENT = re.compile(r"숨|호흡|의식|쓰러|가슴.*(아파|아프|아픈|통증|답답)|과다|많이\s*먹었|발작|경련|죽을\s*것|죽고\s*싶")
SAFE = "이 부분은 약과 몸 상태를 아는 약사나 의사에게 물어보셔야 합니다. 처방받은 약국 전화번호는 약봉투에 적혀 있습니다. 약의 양이나 횟수를 스스로 바꾸지 마세요."
SUGGEST = ["오늘 먹을 약 알려줘", "다음 약은 언제야?", "아침 약 먹었나?", "약이 며칠 남았어?"]


def amount(d) -> str:
    return f" {d['amount']:g}{d['unit'] or ''}" if d["amount"] is not None else ""


def reply(text, kind="record", source="내 복약 기록", suggestions=SUGGEST):
    return {"answer": text, "kind": kind, "source": source, "suggestions": suggestions}


def answer(c, uid: int, q: str, now, drugs=None) -> dict:
    t = re.sub(r"\s+", " ", q).strip()
    if URGENT.search(t):
        return reply("위급하거나 약을 너무 많이 드신 것 같다면 지금 바로 119에 전화하세요. 가까운 사람에게도 알려 주세요.", "urgent", None, [])
    if ADVICE.search(t):
        return reply(SAFE, "refer", None)
    meds = [schedule.med_dict(r) for r in c.execute("SELECT * FROM medications WHERE user_id=? AND stopped_at IS NULL", (uid,))]
    day = now.date() - timedelta(days=1) if "어제" in t else now.date() + timedelta(days=1) if "내일" in t else now.date()
    word = {-1: "어제", 0: "오늘", 1: "내일"}[(day - now.date()).days]
    info = schedule.day(c, uid, day.isoformat(), now)
    slot = next((s for s, k in (("morning", "아침"), ("lunch", "점심"), ("evening", "저녁"), ("bedtime", "자기 전"), ("bedtime", "자기전"), ("bedtime", "취침")) if k in t), None)
    named = [m for m in meds if (key := re.sub(r"[\d(].*$", "", m["name"])) and len(key) >= 2 and key in t.replace(" ", "")]
    if not meds and not info["total"] and re.search(r"약|복용|먹", t):
        return reply("아직 등록한 약이 없습니다. 첫 화면의 ‘약봉투 찍기’에서 약을 등록해 주세요.")
    if named and not re.search(r"먹었|드셨|복용했", t):
        out = []
        for m in named[:3]:
            when = ", ".join(SLOT_KO[s] for s in m["slots"])
            meal = {"before": " 식전", "after": " 식후"}.get(m["meal"], "")
            out.append(f"{m['name']}은(는) 하루 {m['times']}회 ({when}{meal}){', 1회' + amount(m) if m['amount'] is not None else ''}, {m['days']}일분으로 등록되어 있습니다. 마지막 날은 {_day(m['end_date'])}입니다.")
        hit = drugs.search(named[0]["name"], 1, 0.9) if drugs and re.search(r"무슨|어떤|효능|효과|왜|뭐", t) else []
        if hit:
            e = hit[0]
            out.append(f"공식 의약품 목록: {e['name']} ({e['company']})." + (f" {e['effect'][:200]}" if e.get("effect") else " 효능 자료는 이 앱에 들어 있지 않으니 약사에게 물어보시거나 식약처 의약품안전나라에서 확인해 주세요."))
            return reply("\n".join(out), source="내 복약 기록, 건강보험심사평가원 의약품표준코드")
        return reply("\n".join(out))
    if re.search(r"남았|언제까지|며칠", t):
        left = [m for m in (named or meds) if m["end_date"] >= now.date().isoformat()]
        if not left:
            return reply("남은 복용 일정이 없습니다.")
        return reply("\n".join(f"{m['name']}: {_day(m['end_date'])}까지 ({(schedule.parse_date(m['end_date']) - now.date()).days + 1}일 남음)" for m in left))
    if re.search(r"다음|몇\s*시|언제", t) and not slot:
        for d in range(0, 8):
            day2 = schedule.day(c, uid, (now.date() + timedelta(days=d)).isoformat(), now)
            for s in day2["slots"]:
                wait = [x for x in s["doses"] if x["status"] == "upcoming"]
                if wait:
                    w = {0: "오늘", 1: "내일"}.get(d, _day(day2["date"]))
                    return reply(f"다음 약은 {w} {s['label']} {_time(s['time'])}입니다.\n" + "\n".join(f"• {x['name']}{amount(x)}" for x in wait))
        return reply("예정된 복용 일정이 없습니다.")
    if re.search(r"먹었|드셨|복용했|기록", t):
        rows = [(s, x) for s in info["slots"] if not slot or s["slot"] == slot for x in s["doses"] if not named or x["med_id"] in [m["id"] for m in named]]
        if not rows:
            return reply(f"{word} {SLOT_KO[slot] + ' ' if slot else ''}복용 일정이 없습니다.")
        done = [f"{s['label']} {x['name']}" for s, x in rows if x["taken_at"]]
        none = [f"{s['label']} {x['name']}" for s, x in rows if not x["taken_at"]]
        parts = []
        if done:
            parts.append(f"{word} 복용 완료로 기록한 약: " + ", ".join(done))
        if none:
            parts.append("아직 기록이 없는 약: " + ", ".join(none) + "\n기록이 없다고 해서 안 드셨다는 뜻은 아닙니다. 남은 약의 개수를 확인해 보시고, 확실하지 않으면 더 드시기 전에 약사에게 물어보세요.")
        return reply("\n".join(parts))
    if re.search(r"약|복용|먹|오늘|내일|어제", t):
        rows = [s for s in info["slots"] if not slot or s["slot"] == slot]
        if not rows:
            return reply(f"{word} {SLOT_KO[slot] + ' ' if slot else ''}복용 일정이 없습니다.")
        return reply(f"{word} 복용 일정입니다.\n" + "\n".join(f"{s['label']} {_time(s['time'])}: " + ", ".join(x["name"] + amount(x) + (" (완료)" if x["taken_at"] else "") for x in s["doses"]) for s in rows))
    return reply("등록한 약, 복용 시간, 복용 기록을 찾아 드릴 수 있습니다. 아래에서 골라 보세요.", "help", None)


def _day(d: str) -> str:
    _, m, day = d.split("-")
    return f"{int(m)}월 {int(day)}일"


def _time(t: str) -> str:
    h, m = map(int, t.split(":"))
    return f"{'오전' if h < 12 else '오후'} {(h - 1) % 12 + 1}시" + (f" {m}분" if m else "")
