"""페이지 이미지에서 글자 줄을 잘라 학습용 묶음(.bin + .idx.json)으로 만든다.

정답 상자를 조금씩 흔들어 실제 검출기가 상자를 살짝 크거나 작게 잡는 경우를 흉내 낸다.
"""
import argparse
import json
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from ..engine import crop_quad

ROOT = Path(__file__).resolve().parents[2]


def crops(job):
    base, row, jitter = job
    cv2.setNumThreads(1)
    img = cv2.imread(str(Path(base) / "images" / row["image"]))
    r = np.random.default_rng(zlib.crc32(row["image"].encode()) if jitter else 0)
    out = []
    for l in row["lines"]:
        q = np.float32(l["quad"])
        h = np.linalg.norm(q[3] - q[0])
        c = q.mean(0)
        if jitter:
            ux, uy = (q[1] - q[0]) / max(np.linalg.norm(q[1] - q[0]), 1), (q[3] - q[0]) / max(h, 1)
            grow = lambda lo, hi: r.uniform(lo, hi) * h  # noqa: E731
            q = q + np.float32([-ux * grow(-.02, .3) - uy * grow(-.04, .18), ux * grow(-.02, .3) - uy * grow(-.04, .18),
                                ux * grow(-.02, .3) + uy * grow(-.04, .18), -ux * grow(-.02, .3) + uy * grow(-.04, .18)])
        else:
            q = c + (q - c) + np.sign(q - c) * h * 0.08
        im = np.ascontiguousarray(crop_quad(img, q))
        w = max(16, round(im.shape[1] * 48 / im.shape[0]))
        im = cv2.resize(im, (w, 48), interpolation=cv2.INTER_LINEAR)
        ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 96])
        out.append((buf.tobytes(), w, l["text"], l["role"], row["condition"]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--jitter", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    base = ROOT / "data" / a.data
    rows = [json.loads(l) for l in open(base / "labels.jsonl", encoding="utf-8")]
    out = ROOT / "data/crops" / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    idx, pos = [], 0
    with open(out.with_suffix(".bin"), "wb") as f, ProcessPoolExecutor(a.workers) as ex:
        for part in ex.map(crops, [(str(base), r, a.jitter) for r in rows], chunksize=8):
            for buf, w, text, role, cond in part:
                f.write(buf)
                idx.append([pos, len(buf), w, text, role, cond])
                pos += len(buf)
    out.with_suffix(".idx.json").write_text(json.dumps(idx, ensure_ascii=False), "utf-8")
    print(a.out, len(idx), "줄", round(pos / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
