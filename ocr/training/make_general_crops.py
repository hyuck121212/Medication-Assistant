"""라벨 없는 실제 사진에서 글자 줄을 잘라, 학습 중 공개 모델의 출력을 유지하는 데(증류) 쓸 묶음을 만든다.

HumynLabs 사진(CC BY 4.0) 가운데 정답을 만든 개발용·시험용 사진은 넣지 않는다. 글자 내용은 저장하지 않는다.
"""
import json
from pathlib import Path

import cv2

from ..engine import MODELS, Detector, crop_quad
from .make_real_labels import load

ROOT = Path(__file__).resolve().parents[2]


def main():
    cv2.setNumThreads(2)
    det = Detector(MODELS / "pretrained/PP-OCRv6_small_det_onnx/inference.onnx")
    held = {k.lower() for part in load().values() for k in part}
    photos = [p for p in sorted((ROOT / "data/raw/photos").rglob("*")) if p.suffix.lower() in (".jpg", ".jpeg", ".png") and p.stem.lower() not in held]
    out, idx, pos = ROOT / "data/crops/general", [], 0
    with open(out.with_suffix(".bin"), "wb") as f:
        for p in photos:
            img = cv2.imread(str(p))
            k = 2000 / max(img.shape[:2])
            img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img
            for q in det(img):
                c = crop_quad(img, q)
                w = max(16, round(c.shape[1] * 48 / c.shape[0]))
                if c.shape[0] < 10 or w > 880:
                    continue
                buf = cv2.imencode(".jpg", cv2.resize(c, (w, 48), interpolation=cv2.INTER_LINEAR), [cv2.IMWRITE_JPEG_QUALITY, 96])[1].tobytes()
                f.write(buf)
                idx.append([pos, len(buf), w, "", "general", "real"])
                pos += len(buf)
    out.with_suffix(".idx.json").write_text(json.dumps(idx), "utf-8")
    print(len(photos), "장", len(idx), "줄", round(pos / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
