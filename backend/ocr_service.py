"""업로드한 사진을 메모리에서만 처리한다. 파일로 저장하지 않고 인식한 글도 로그에 남기지 않는다."""
import io
import threading
import time

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

MAX_PIXELS = 50_000_000


class BadImage(ValueError):
    pass


def decode(data: bytes) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ("JPEG", "PNG", "WEBP"):
                raise BadImage("JPG, PNG, WEBP 사진만 사용할 수 있습니다.")
            if im.width * im.height > MAX_PIXELS:
                raise BadImage("사진이 너무 큽니다. 크기를 줄여서 다시 시도해 주세요.")
            if min(im.size) < 64:
                raise BadImage("사진이 너무 작습니다. 약봉투가 크게 보이게 다시 찍어 주세요.")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise BadImage("사진 파일을 열 수 없습니다. 다른 사진을 골라 주세요.") from None
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise BadImage("사진 파일을 열 수 없습니다. 다른 사진을 골라 주세요.")
    s = 2400 / max(img.shape[:2])
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img


class OcrService:
    """모델은 처음 쓸 때 한 번만 읽는다. CPU가 겹치지 않게 사진은 한 장씩 처리한다."""

    def __init__(self):
        self._lock, self._reader, self._drugs = threading.Lock(), None, None

    @property
    def drugs(self):
        if self._drugs is None:
            from ocr.drugs import DrugIndex
            self._drugs = DrugIndex()
        return self._drugs

    def _load(self):
        if self._reader is None:
            from ocr.engine import OcrEngine
            from ocr.parse import Parser
            engine, parser = OcrEngine(), Parser(self.drugs)
            engine(np.full((320, 320, 3), 255, np.uint8))
            self._reader = engine, parser
        return self._reader

    def warm(self):
        with self._lock:
            self._load()

    def read(self, data: bytes) -> dict:
        img = decode(data)
        with self._lock:
            engine, parser = self._load()
            t = time.perf_counter()
            lines = engine(img)
            out = parser(lines)
        from ocr.parse import ask_all
        from ocr.preprocess import BLURRY, sharpness
        h, w = img.shape[:2]
        blurry = sharpness(img) < BLURRY
        if blurry:
            ask_all(out, "사진이 흐려요")
        return {**out, "found": bool(out["medications"]), "line_count": len(lines), "blurry": blurry, "image": {"width": w, "height": h}, "engine": engine.name,
                "seconds": round(time.perf_counter() - t, 2)}
