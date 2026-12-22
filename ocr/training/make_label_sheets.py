"""실사진에서 글자 줄을 잘라 번호를 붙인 판을 만든다. 사람이 보고 전사할 때 쓴다.

인식 결과는 일부러 보여 주지 않는다(정답이 특정 모델에 끌려가지 않게 하기 위해서).
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from ..engine import MODELS, Detector, crop_quad

ROOT = Path(__file__).resolve().parents[2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max", type=int, default=30)
    a = ap.parse_args()
    det = Detector(MODELS / "pretrained" / "PP-OCRv6_medium_det_onnx" / "inference.onnx", side=1600)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for f in a.images:
        img = cv2.imread(f)
        s = 1600 / max(img.shape[:2])
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img
        quads = det(img)
        pick = sorted({int(i) for i in np.linspace(0, len(quads) - 1, min(a.max, len(quads)))})
        rows = []
        for i in pick:
            c = np.ascontiguousarray(crop_quad(img, quads[i]))
            c = cv2.resize(c, None, fx=44 / c.shape[0], fy=44 / c.shape[0], interpolation=cv2.INTER_CUBIC)[:, :820]
            row = np.full((50, 900, 3), 255, np.uint8)
            row[3:47, 70:70 + c.shape[1]] = c
            cv2.putText(row, str(i), (4, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 220), 2)
            rows.append(row)
        half = -(-len(rows) // 2)
        rows += [np.full_like(rows[0], 255)] * (2 * half - len(rows))
        cv2.imwrite(str(out / (Path(f).stem + ".png")), np.hstack([np.vstack(rows[:half]), np.vstack(rows[half:])]))
        (out / (Path(f).stem + ".json")).write_text(json.dumps({"source": Path(f).name, "size": 1600, "quads": {i: quads[i].round(1).tolist() for i in pick}}), "utf-8")
        print(Path(f).name, len(quads), "줄 중", len(pick))


if __name__ == "__main__":
    main()
