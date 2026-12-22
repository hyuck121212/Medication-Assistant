"""공개 모델과 데이터를 공식 배포처에서 내려받는다.

사용 예:
    python scripts/download_assets.py models      # 앱 실행에 필요한 ONNX 모델
    python scripts/download_assets.py experiments # 비교 실험용 모델까지
    python scripts/download_assets.py data        # 의약품 목록, 실사진 평가 자료
이미 받은 파일은 건너뛴다. 받은 모델은 models/SHA256SUMS.json 의 SHA256과 비교한다.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UA = {"User-Agent": "Mozilla/5.0 (asset-downloader)"}
HF = "https://huggingface.co"

APP_MODELS = ["PaddlePaddle/PP-OCRv6_small_det_onnx", "PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx"]
EXPERIMENT_MODELS = [
    "PaddlePaddle/PP-OCRv6_tiny_det_onnx",
    "PaddlePaddle/PP-OCRv6_medium_det_onnx",
    "PaddlePaddle/PP-OCRv5_mobile_det_onnx",
    "PaddlePaddle/korean_PP-OCRv5_mobile_rec_safetensors",  # 추가 학습의 시작 가중치
]
PHOTO_SETS = [
    "HumynLabs/Korean_Receipts_Dataset",
    "HumynLabs/Korean_Product_Labels_Image_Dataset",
    "HumynLabs/Korean_Warning_Labels_Dataset",
]


def fetch(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    tmp.replace(dest)
    return dest


def hf_files(kind: str, repo: str) -> list[str]:
    url = f"{HF}/api/{kind}/{repo}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return [s["rfilename"] for s in json.load(r)["siblings"] if not s["rfilename"].startswith(".")]


def hf_repo(kind: str, repo: str, dest: Path) -> list[Path]:
    prefix = "" if kind == "models" else "datasets/"
    jobs = []
    with ThreadPoolExecutor(8) as ex:
        for name in hf_files(kind, repo):
            url = f"{HF}/{prefix}{repo}/resolve/main/{urllib.parse.quote(name)}"
            jobs.append(ex.submit(fetch, url, dest / name.replace(" ", "_")))
    return [j.result() for j in jobs]


def record_hashes(files: list[Path]) -> None:
    out = ROOT / "models" / "SHA256SUMS.json"
    known = json.loads(out.read_text("utf-8")) if out.exists() else {}
    for f in files:
        if f.suffix == ".onnx":
            name, got = f.relative_to(ROOT).as_posix(), hashlib.sha256(f.read_bytes()).hexdigest()
            if known.setdefault(name, got) != got:
                sys.exit(f"{name}: 실험에 쓴 파일과 해시가 다릅니다. 배포처의 파일이 바뀌었는지 확인하세요.")
    out.write_text(json.dumps(known, indent=2, sort_keys=True), "utf-8")


def main(what: str) -> None:
    files: list[Path] = []
    if what in ("models", "experiments"):
        repos = APP_MODELS + (EXPERIMENT_MODELS if what == "experiments" else [])
        for repo in repos:
            files += hf_repo("models", repo, ROOT / "models" / "pretrained" / repo.split("/")[1])
        record_hashes(files)
    elif what == "data":
        for repo in PHOTO_SETS:
            files += hf_repo("datasets", repo, ROOT / "data" / "raw" / "photos" / repo.split("/")[1])
    else:
        sys.exit(__doc__)
    for f in files:
        print(f.relative_to(ROOT).as_posix(), f.stat().st_size)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
