"""실제 휴대폰 사진(HumynLabs, CC BY 4.0)의 줄 정답을 만든다.

정답은 OCR 결과를 보지 않은 상태에서 make_label_sheets.py가 만든 번호표를 눈으로 읽어 적었다.
사람 이름이 있는 줄, 잘린 줄, 손글씨, 확신할 수 없는 줄은 뺐다. 약봉투가 아니라 '실제 촬영 조건' 참고용이다.
영수증의 거래번호 같은 글자가 있어 정답 파일(data/real/labels.json)은 저장소에 넣지 않는다.
상자는 검출기가 찾은 것이므로 이 자료로 검출 재현율은 말할 수 없다.
"""
import argparse
import json
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
LABELS = ROOT / "data/real/labels.json"  # {"dev": {사진 이름: {번호: 글자}}, "test": …}


def load():
    return json.loads(LABELS.read_text("utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheets", required=True, help="make_label_sheets.py가 만든 json 폴더")
    a = ap.parse_args()
    for split, table in load().items():
        out = ROOT / "data/real" / split
        (out / "images").mkdir(parents=True, exist_ok=True)
        n = 0
        with open(out / "labels.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for stem, lines in table.items():
                meta = json.loads((Path(a.sheets) / f"{stem}.json").read_text("utf-8"))
                kind = "receipt" if "Receipts" in stem else "product_label"
                folder = "Korean_Receipts_Dataset" if kind == "receipt" else "Korean_Product_Labels_Image_Dataset"
                img = cv2.imread(str(ROOT / "data/raw/photos" / folder / meta["source"]))
                k = meta["size"] / max(img.shape[:2])
                if k < 1:
                    img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(out / "images" / f"{stem}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
                row = {"image": f"{stem}.jpg", "doc": stem, "condition": "real", "layout": kind, "origin": "real_photo",
                       "lines": [{"text": t, "quad": meta["quads"][i], "role": "text"} for i, t in lines.items()]}
                n += len(lines)
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(split, len(table), "장", n, "줄")


if __name__ == "__main__":
    main()
