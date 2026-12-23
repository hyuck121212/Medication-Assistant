"""비교 실험용 전처리. BGR 이미지를 받아 같은 크기 또는 확대된 BGR 이미지를 돌려준다."""
from __future__ import annotations

import cv2
import numpy as np


def _on_l(img, fn):
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[..., 0] = fn(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def clahe(img):
    return _on_l(img, cv2.createCLAHE(2.0, (8, 8)).apply)


def illumination(img):
    """넓은 배경 밝기로 나눠 그림자와 조명 얼룩을 줄인다."""
    def fn(l):
        s = 256 / max(l.shape)
        small = cv2.morphologyEx(cv2.resize(l, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        bg = cv2.resize(cv2.GaussianBlur(small, (0, 0), 6), l.shape[::-1]).astype(np.float32)
        return np.clip(l / np.maximum(bg, 24) * 225, 0, 255).astype(np.uint8)
    return _on_l(img, fn)


def denoise(img):
    return cv2.bilateralFilter(img, 5, 35, 5)


def sharpen(img):
    return cv2.addWeighted(img, 1.8, cv2.GaussianBlur(img, (0, 0), 2.0), -0.8, 0)


def upscale(img):
    return cv2.resize(img, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)


def binarize(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    k = max(31, (max(g.shape) // 40) | 1)
    return cv2.cvtColor(cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, k, 12), cv2.COLOR_GRAY2BGR)


def sharpness(img) -> float:
    """긴 변 1280 기준 라플라시안 분산. 낮을수록 흐리다."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    s = 1280 / max(g.shape)
    return float(cv2.Laplacian(cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.CV_64F).var())


BLURRY = 50  # 가상 검증 자료에서 흐린 사진은 9~46, 나머지는 64 이상, 실제 사진은 300 이상이었다

METHODS = {
    "none": lambda x: x, "clahe": clahe, "illumination": illumination, "denoise": denoise, "sharpen": sharpen, "upscale": upscale,
    "binarize": binarize, "illumination+sharpen": lambda x: sharpen(illumination(x)),
}
