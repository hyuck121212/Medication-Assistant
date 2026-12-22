"""ONNX Runtime으로 문자 검출과 인식을 수행한다. PaddlePaddle이나 PyTorch 없이 CPU에서 돈다."""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
import pyclipper

from .preprocess import METHODS

MODELS = Path(__file__).resolve().parents[1] / "models"
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


@dataclass
class Line:
    text: str
    conf: float                 # 글자 확률 평균
    quad: np.ndarray            # 4x2, 입력 이미지 좌표
    min_conf: float = 0.0       # 가장 낮은 글자 확률
    char_confs: list[float] = field(default_factory=list)

    @property
    def height(self) -> float:
        q = self.quad
        return float((np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2)


def session(path: Path, threads: int | None = None) -> ort.InferenceSession:
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = threads or int(os.getenv("OCR_THREADS", "0") or 0) or min(8, os.cpu_count() or 4)
    opt.log_severity_level = 3
    return ort.InferenceSession(str(path), opt, providers=["CPUExecutionProvider"])


def order_quad(pts: np.ndarray) -> np.ndarray:
    """왼쪽 위부터 시계 방향으로 정렬한다."""
    pts = pts[np.argsort(pts[:, 0])]
    left, right = pts[:2][np.argsort(pts[:2, 1])], pts[2:][np.argsort(pts[2:, 1])]
    return np.float32([left[0], right[0], right[1], left[1]])


def crop_quad(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    q = np.float32(quad)
    w = int(round(max(np.linalg.norm(q[0] - q[1]), np.linalg.norm(q[3] - q[2]))))
    h = int(round(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2]))))
    w, h = max(w, 2), max(h, 2)
    M = cv2.getPerspectiveTransform(q, np.float32([[0, 0], [w, 0], [w, h], [0, h]]))
    out = cv2.warpPerspective(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return np.rot90(out) if h >= 1.8 * w and h > 24 else out


class Detector:
    def __init__(self, path: Path, side: int = 1280, thresh=0.3, box_thresh=0.55, unclip=1.6):
        self.s, self.side, self.thresh, self.box_thresh, self.unclip = session(path), side, thresh, box_thresh, unclip

    def __call__(self, img: np.ndarray) -> list[np.ndarray]:
        h, w = img.shape[:2]
        r = min(self.side / max(h, w), 2.0)
        nh, nw = max(32, round(h * r / 32) * 32), max(32, round(w * r / 32) * 32)
        x = (cv2.resize(img, (nw, nh)).astype(np.float32) / 255 - MEAN) / STD
        prob = self.s.run(None, {self.s.get_inputs()[0].name: x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0, 0]
        contours, _ = cv2.findContours((prob > self.thresh).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for c in contours:
            if len(c) < 4:
                continue
            rect = cv2.minAreaRect(c)
            if min(rect[1]) < 3:
                continue
            pts = cv2.boxPoints(rect)
            x0, y0 = np.maximum(np.floor(pts.min(0)).astype(int), 0)
            x1, y1 = np.ceil(pts.max(0)).astype(int) + 1
            region = prob[y0:y1, x0:x1]
            mask = np.zeros(region.shape, np.uint8)
            cv2.fillPoly(mask, [(pts - [x0, y0]).astype(np.int32)], 1)
            if cv2.mean(region, mask)[0] < self.box_thresh:
                continue
            area, peri = rect[1][0] * rect[1][1], 2 * sum(rect[1])
            po = pyclipper.PyclipperOffset()
            po.AddPath(pts.astype(np.int64).tolist(), pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
            grown = po.Execute(area * self.unclip / peri)
            if len(grown) != 1:
                continue
            q = order_quad(cv2.boxPoints(cv2.minAreaRect(np.array(grown[0], np.float32))))
            boxes.append(np.clip(q * [w / nw, h / nh], 0, [w - 1, h - 1]).astype(np.float32))
        boxes.sort(key=lambda b: (b[:, 1].mean(), b[:, 0].mean()))
        return boxes


def load_charset(path: Path) -> list[str]:
    chars, on = [], False
    for ln in path.read_text("utf-8").splitlines():
        if ln.strip() == "character_dict:":
            on = True
        elif on:
            m = re.match(r"\s*- (.*)$", ln)
            if not m:
                break
            v = m.group(1)
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1].replace("''", "'") if v[0] == "'" else v[1:-1].encode().decode("unicode_escape") if "\\" in v else v[1:-1]
            chars.append(v)
    return ["", *chars, " "]


class Recognizer:
    def __init__(self, path: Path, charset: Path | None = None, batch: int = 8):
        self.s = session(path)
        self.chars = load_charset(charset or path.parent / "inference.yml")
        self.batch = batch

    @staticmethod
    def prepare(crop: np.ndarray, width: int | None = None) -> np.ndarray:
        h, w = crop.shape[:2]
        nw = max(16, int(np.ceil(48 * w / h)))
        x = cv2.resize(crop, (min(nw, width or nw), 48), interpolation=cv2.INTER_LINEAR)
        x = (x.astype(np.float32) / 255 - 0.5) / 0.5
        if width and x.shape[1] < width:
            x = np.pad(x, ((0, 0), (0, width - x.shape[1]), (0, 0)))
        return x.transpose(2, 0, 1)

    def __call__(self, crops: list[np.ndarray]) -> list[tuple[str, float, float, list[float]]]:
        out: list = [None] * len(crops)
        ratio = [c.shape[1] / max(1, c.shape[0]) for c in crops]
        order = np.argsort(ratio)
        for i in range(0, len(order), self.batch):
            idx = order[i:i + self.batch]
            width = min(2400, max(160, int(np.ceil(48 * max(ratio[k] for k in idx) / 8) * 8)))
            x = np.stack([self.prepare(crops[k], width) for k in idx])
            p = self.s.run(None, {self.s.get_inputs()[0].name: x})[0]
            for k, probs in zip(idx, p):
                out[k] = self.decode(probs)
        return out

    def decode(self, probs: np.ndarray):
        best, conf = probs.argmax(1), probs.max(1)
        keep = (best > 0) & np.r_[True, best[1:] != best[:-1]]
        text = unicodedata.normalize("NFC", "".join(self.chars[i] for i in best[keep]))
        cs = [round(float(c), 3) for c in conf[keep]]
        return (text, float(np.mean(cs)), min(cs), cs) if cs else ("", 0.0, 0.0, [])


class OcrEngine:
    def __init__(self, det: Path | None = None, rec: Path | None = None, charset: Path | None = None, side: int = 1280, pre: str = "illumination"):
        self.fix = METHODS[pre]  # 조명 보정: 가상 약봉투 성능은 그대로이고 실제 사진의 오류가 줄어 기본으로 쓴다
        pre = MODELS / "pretrained"
        tuned = MODELS / "weights" / "medbag_rec.onnx"
        base = pre / "korean_PP-OCRv5_mobile_rec_onnx"
        self.det = Detector(det or pre / "PP-OCRv6_small_det_onnx" / "inference.onnx", side=side)
        rec = rec or (tuned if tuned.exists() else base / "inference.onnx")
        self.rec = Recognizer(rec, charset or base / "inference.yml")
        self.name = f"{Path(det).parent.name if det else 'PP-OCRv6_small_det'} + {rec.stem if rec == tuned else rec.parent.name}"

    def __call__(self, img: np.ndarray, min_conf: float = 0.3) -> list[Line]:
        img = self.fix(img)
        quads = self.det(img)
        res = self.rec([crop_quad(img, q) for q in quads])
        return [Line(t, c, q, m, cs) for q, (t, c, m, cs) in zip(quads, res) if t.strip() and c >= min_conf]
