"""엔진과 전처리를 골라 평가하고 reports/ 에 JSON으로 남긴다.

예) python -m ocr.run_eval --data synthetic/val --engine onnx --name v5_base
    python -m ocr.run_eval --data real/receipts --engine easyocr --limit 10
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

import cv2

from . import evaluate as ev
from .engines import build
from .parse import Parser, ask_all
from .preprocess import BLURRY, sharpness

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--engine", default="onnx")
    ap.add_argument("--det")
    ap.add_argument("--rec")
    ap.add_argument("--side", type=int, default=1280)
    ap.add_argument("--pre", default="none")
    ap.add_argument("--conditions", default="")
    ap.add_argument("--every", type=int, default=1, help="문서 n개마다 하나만")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--name", required=True)
    a = ap.parse_args()
    base = ROOT / "data" / a.data
    rows = [json.loads(l) for l in open(base / "labels.jsonl", encoding="utf-8")]
    if a.conditions:
        rows = [r for r in rows if r["condition"] in a.conditions.split(",")]
    docs = sorted({r["doc"] for r in rows})[::a.every]
    rows = [r for r in rows if r["doc"] in docs]
    rows = rows[:a.limit] if a.limit else rows
    engine, parser = build(a), Parser()
    engine(cv2.imread(str(base / "images" / rows[0]["image"])))  # 첫 실행 준비 시간은 재지 않는다
    groups: dict[str, dict] = {}
    details = []
    for r in rows:
        img = cv2.imread(str(base / "images" / r["image"]))
        t = time.perf_counter()
        lines = engine(img)
        parsed = parser(lines) if "medications" in r else None
        if parsed and sharpness(img) < BLURRY:
            ask_all(parsed, "사진이 흐려요")
        dt = time.perf_counter() - t
        sl = ev.score_lines(r["lines"], lines)
        sf = ev.score_fields(r, parsed) if parsed else None
        details.append({"image": r["image"], "wrong_lines": sl["wrong"], "bad_fields": sf["bad"] if sf else []})
        for g in ("all", f"cond:{r['condition']}", f"layout:{r['layout']}"):
            d = groups.setdefault(g, {"line": {}, "field": {}, "t": []})
            ev.add(d["line"], sl)
            if sf:
                ev.add(d["field"], sf)
            d["t"].append(dt)
    res = {k: ev.summary(d["line"], d["field"] or None, d["t"]) for k, d in groups.items()}
    out = ROOT / "reports" / "runs" / f"{a.name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"config": vars(a), "images": len(rows), "cpu": platform.processor(), "results": res, "details": details},
                              ensure_ascii=False, indent=1), "utf-8")
    print(a.name, len(rows), "장", json.dumps(res["all"], ensure_ascii=False))
    for k, v in res.items():
        if k != "all":
            print("  ", k, {x: v.get(x) for x in ("cer", "line_acc", "name_acc", "times_acc", "days_acc", "amount_acc", "med_all_ok", "wrong_confirmed")})


if __name__ == "__main__":
    main()
