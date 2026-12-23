"""합성/실사진 라벨로 문자 인식과 정보 추출 성능을 잰다.

지표: 줄 CER, 줄 정확도, 검출 재현율, 필드별 정확도(이름·횟수·일수·1회량), 약 단위 전체 일치율,
      누락률, 잘못 확정률(status=ok인데 틀린 값), 확인 요청률, 처리 시간 p50/p95
"""
from __future__ import annotations

import re
import unicodedata

import cv2
import numpy as np

from .drugs import edit_distance


def clean(t: str) -> str:
    """띄어쓰기와 호환 문자 차이는 오류로 세지 않는다. 그 밖의 글자·숫자·기호 차이는 모두 오류다."""
    t = unicodedata.normalize("NFKC", t).replace("µ", "μ").replace("‧", "·").replace("•", "·").replace("・", "·").replace("ㆍ", "·")
    return re.sub(r"\s", "", t)


def match_lines(gt: list[dict], pred: list) -> dict[int, list]:
    """예측 줄의 중심이 정답 사각형 안에 있으면 그 줄에 배정한다."""
    out: dict[int, list] = {}
    polys = [np.float32(g["quad"]) for g in gt]
    for p in pred:
        c = tuple(float(v) for v in p.quad.mean(0))
        d = [cv2.pointPolygonTest(q, c, True) for q in polys]
        i = int(np.argmax(d))
        if d[i] >= 0:
            out.setdefault(i, []).append(p)
    for v in out.values():
        v.sort(key=lambda p: p.quad[:, 0].mean())
    return out


def score_lines(gt: list[dict], pred: list) -> dict:
    m = match_lines(gt, pred)
    err = n = ok = 0
    wrong = []
    for i, g in enumerate(gt):
        a, b = clean(g["text"]), clean("".join(p.text for p in m.get(i, [])))
        e = min(edit_distance(a, b), len(a))
        err, n, ok = err + e, n + len(a), ok + (e == 0)
        if e:
            wrong.append({"role": g.get("role", ""), "gt": g["text"], "pred": " ".join(p.text for p in m.get(i, []))})
    return {"err": err, "chars": n, "ok": ok, "lines": len(gt), "found": len(m), "wrong": wrong}


KEYS = ("name", "times", "days", "amount")


def same(k: str, gt: dict, pred: dict) -> bool:
    v = pred[k]["value"]
    if k == "name":
        return v is not None and clean(v) == clean(gt["name"])
    g = gt[k]
    if g is None or v is None:
        return g is None and v is None
    return abs(float(g) - float(v)) < 1e-6


def score_fields(row: dict, parsed: dict) -> dict:
    """약 이름의 편집 거리로 정답과 예측을 일대일로 짝짓고 필드별로 센다."""
    s = {k: {"n": 0, "ok": 0, "missing": 0, "confirmed_wrong": 0, "check": 0} for k in KEYS}
    s |= {"meds": 0, "all_ok": 0, "extra": 0, "cand1": 0, "cand5": 0, "bad": []}
    if row.get("common"):  # 앞면만 있는 봉투
        for k in ("times", "days"):
            f = parsed["common"][k]
            _count(s[k], f, f["value"] == row["common"][k])
        s["extra"] += len(parsed["medications"])
        return s
    pred = list(parsed["medications"])
    for g in row["medications"]:
        s["meds"] += 1
        best = min(pred, key=lambda p: edit_distance(clean(p["name"]["value"] or ""), clean(g["name"])), default=None)
        if best is None or edit_distance(clean(best["name"]["value"] or ""), clean(g["name"])) > 0.6 * len(clean(g["name"])):
            for k in KEYS:
                s[k]["n"] += 1
                s[k]["missing"] += 1
            s["bad"].append({"gt": {k: g[k] for k in KEYS}, "pred": None})
            continue
        pred.remove(best)
        right = {k: same(k, g, best) for k in KEYS}
        for k in KEYS:
            _count(s[k], best[k], right[k])
        names = [c["name"] for c in best["name"].get("candidates", [])]
        s["cand1"] += names[:1] == [g["official"]]
        s["cand5"] += g["official"] in names
        s["all_ok"] += all(right.values())
        if not all(right.values()):
            s["bad"].append({"gt": {k: g[k] for k in KEYS}, "pred": {k: [best[k]["value"], best[k]["status"], best[k]["raw"]] for k in KEYS}})
    s["extra"] = len(pred)
    return s


def _count(c: dict, f: dict, right: bool) -> None:
    c["n"] += 1
    c["ok"] += right
    c["missing"] += f["value"] is None and not right
    c["check"] += f["status"] == "check"
    c["confirmed_wrong"] += f["status"] == "ok" and not right


def add(a: dict, b: dict) -> dict:
    for k, v in b.items():
        a[k] = add(a.get(k, {}), v) if isinstance(v, dict) else a.get(k, type(v)()) + v
    return a


def summary(line: dict, fld: dict | None, times: list[float]) -> dict:
    pct = lambda x, y: round(100 * x / y, 2) if y else None  # noqa: E731
    out = {"cer": pct(line["err"], line["chars"]), "line_acc": pct(line["ok"], line["lines"]), "det_recall": pct(line["found"], line["lines"])}
    if fld:
        for k in KEYS:
            out[f"{k}_acc"] = pct(fld[k]["ok"], fld[k]["n"])
        n = sum(fld[k]["n"] for k in KEYS)
        out |= {"med_all_ok": pct(fld["all_ok"], fld["meds"]), "cand_top1": pct(fld["cand1"], fld["meds"]), "cand_top5": pct(fld["cand5"], fld["meds"]),
                "missing": pct(sum(fld[k]["missing"] for k in KEYS), n), "wrong_confirmed": pct(sum(fld[k]["confirmed_wrong"] for k in KEYS), n),
                "check_rate": pct(sum(fld[k]["check"] for k in KEYS), n), "extra_meds": fld["extra"], "meds": fld["meds"]}
    if times:
        out |= {"p50_s": round(float(np.percentile(times, 50)), 3), "p95_s": round(float(np.percentile(times, 95)), 3)}
    return out
