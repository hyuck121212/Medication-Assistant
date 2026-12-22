"""비교 실험용 엔진 모음. 모두 이미지를 받아 Line 목록을 돌려준다."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .engine import MODELS, Detector, Line, OcrEngine, crop_quad, order_quad


def onnx(a):
    det = MODELS / "pretrained" / a.det / "inference.onnx" if a.det else None
    return OcrEngine(det=det, rec=Path(a.rec) if a.rec else None, side=a.side, pre="none")  # 전처리는 build()에서 --pre 로 고른다


def easyocr(a):
    import easyocr as eo
    reader = eo.Reader(["ko", "en"], gpu=False, verbose=False, model_storage_directory=str(MODELS / "pretrained" / "easyocr"))

    def run(img):
        return [Line(t, float(c), order_quad(np.float32(q)), float(c)) for q, t, c in reader.readtext(img) if t.strip()]
    return run


def tesseract(a):
    import tesserocr as ts
    from PIL import Image
    api = ts.PyTessBaseAPI(path=str(MODELS / "pretrained" / "tessdata_best"), lang="kor+eng", psm=ts.PSM.SPARSE_TEXT)

    def run(img):
        api.SetImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        api.SetSourceResolution(150)
        api.Recognize()
        out, it = [], api.GetIterator()
        for w in ts.iterate_level(it, ts.RIL.TEXTLINE) if it else []:
            try:
                t, c, (x0, y0, x1, y1) = w.GetUTF8Text(ts.RIL.TEXTLINE).strip(), w.Confidence(ts.RIL.TEXTLINE) / 100, w.BoundingBox(ts.RIL.TEXTLINE)
            except (RuntimeError, TypeError):
                continue
            if t:
                out.append(Line(t, c, np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]), c))
        return out
    return run


def tesseract_lines(a):
    """검출은 PP-OCR로 하고 인식만 Tesseract로 한다(인식기끼리 공정하게 비교)."""
    import tesserocr as ts
    from PIL import Image
    api = ts.PyTessBaseAPI(path=str(MODELS / "pretrained" / "tessdata_best"), lang="kor+eng", psm=ts.PSM.SINGLE_LINE)
    det = Detector(MODELS / "pretrained" / "PP-OCRv6_small_det_onnx" / "inference.onnx")

    def run(img):
        out = []
        for q in det(img):
            c = crop_quad(img, q)
            c = cv2.copyMakeBorder(cv2.resize(c, None, fx=48 / c.shape[0], fy=48 / c.shape[0], interpolation=cv2.INTER_CUBIC), 8, 8, 8, 8, cv2.BORDER_REPLICATE)
            api.SetImage(Image.fromarray(cv2.cvtColor(np.ascontiguousarray(c), cv2.COLOR_BGR2RGB)))
            t = api.GetUTF8Text().strip()
            if t:
                conf = api.MeanTextConf() / 100
                out.append(Line(t.replace("\n", " "), conf, q, conf))
        return out
    return run


def trocr(a):
    import torch
    from transformers import AutoTokenizer, AutoImageProcessor, VisionEncoderDecoderModel
    repo = "team-lucid/trocr-small-korean"
    proc, tok = AutoImageProcessor.from_pretrained(repo), AutoTokenizer.from_pretrained(repo)
    model = VisionEncoderDecoderModel.from_pretrained(repo).eval()
    det = Detector(MODELS / "pretrained" / "PP-OCRv6_small_det_onnx" / "inference.onnx")

    def run(img):
        quads = det(img)
        out = []
        for i in range(0, len(quads), 8):
            crops = [cv2.cvtColor(np.ascontiguousarray(crop_quad(img, q)), cv2.COLOR_BGR2RGB) for q in quads[i:i + 8]]
            with torch.inference_mode():
                ids = model.generate(proc(crops, return_tensors="pt").pixel_values, max_new_tokens=48)
            for q, t in zip(quads[i:i + 8], tok.batch_decode(ids, skip_special_tokens=True)):
                if t.strip():
                    out.append(Line(t.strip(), 0.5, q, 0.5))
        return out
    return run


def build(a):
    engine = {"onnx": onnx, "easyocr": easyocr, "tesseract": tesseract, "tesseract_lines": tesseract_lines, "trocr": trocr}[a.engine](a)
    if a.pre == "none":
        return engine
    from .preprocess import METHODS
    fn = METHODS[a.pre]

    def run(img):
        x = fn(img)
        lines, k = engine(x), img.shape[1] / x.shape[1]
        for l in lines:  # 확대한 전처리도 원본 좌표로 되돌려 정답 상자와 비교한다
            l.quad = l.quad * k
        return lines
    return run
