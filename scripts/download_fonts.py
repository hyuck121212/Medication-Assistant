"""합성 데이터 생성에 쓰는 SIL OFL 1.1 글꼴을 공식 저장소에서 받는다.

학습용과 평가용 글꼴을 나눠 두어 같은 글꼴이 양쪽에 섞이지 않게 한다.
"""
import io
import json
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "fonts"
GF = "https://github.com/google/fonts/raw/main/ofl/"

FONTS = {
    "train": [
        "nanumgothic/NanumGothic-Regular.ttf", "nanumgothic/NanumGothic-Bold.ttf",
        "nanumgothiccoding/NanumGothicCoding-Regular.ttf", "nanummyeongjo/NanumMyeongjo-Regular.ttf",
        "nanummyeongjo/NanumMyeongjo-Bold.ttf", "gothica1/GothicA1-Regular.ttf", "gothica1/GothicA1-SemiBold.ttf",
        "gowundodum/GowunDodum-Regular.ttf", "dohyeon/DoHyeon-Regular.ttf",
        "ibmplexsanskr/IBMPlexSansKR-Regular.ttf", "ibmplexsanskr/IBMPlexSansKR-Bold.ttf",
    ],
    "train2": [  # 6회차부터 글자 줄 만들기에 더한 글꼴
        "notoserifkr/NotoSerifKR%5Bwght%5D.ttf", "songmyung/SongMyung-Regular.ttf", "sunflower/Sunflower-Medium.ttf", "orbit/Orbit-Regular.ttf",
        "gothica1/GothicA1-Light.ttf", "gothica1/GothicA1-Bold.ttf", "nanumgothic/NanumGothic-ExtraBold.ttf", "nanummyeongjo/NanumMyeongjo-ExtraBold.ttf",
        "ibmplexsanskr/IBMPlexSansKR-Light.ttf", "diphylleia/Diphylleia-Regular.ttf", "gugi/Gugi-Regular.ttf", "stylish/Stylish-Regular.ttf",
    ],
    "val": ["gowunbatang/GowunBatang-Regular.ttf", "gowunbatang/GowunBatang-Bold.ttf"],
    "test": ["notosanskr/NotoSansKR%5Bwght%5D.ttf", "hahmlet/Hahmlet%5Bwght%5D.ttf"],
}
ZIPS = {  # 감열지 프린터 느낌의 비트맵 글꼴(학습)과 평가 전용 고딕
    "train": ("quiple/galmuri", ("Galmuri11.ttf", "Galmuri14.ttf")),
    "test": ("orioncactus/pretendard", ("Pretendard-Regular.ttf", "Pretendard-Bold.ttf")),
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=120).read()


def main():
    for split, items in FONTS.items():
        d = OUT / split
        d.mkdir(parents=True, exist_ok=True)
        for item in items:
            f = d / item.split("/")[-1].replace("%5B", "-").replace("%5D", "")
            if not f.exists():
                f.write_bytes(get(GF + item))
    for split, (repo, names) in ZIPS.items():
        if all((OUT / split / n).exists() for n in names):
            continue
        rel = json.loads(get(f"https://api.github.com/repos/{repo}/releases/latest"))
        assets = [a["browser_download_url"] for a in rel["assets"] if a["name"].endswith(".zip")]
        url = min(assets, key=len)
        with zipfile.ZipFile(io.BytesIO(get(url))) as z:
            for n in names:
                hit = [m for m in z.namelist() if m.endswith("/" + n) or m == n]
                (OUT / split / n).write_bytes(z.read(hit[0]))
    for f in sorted(OUT.rglob("*.ttf")):
        print(f.relative_to(OUT).as_posix(), f.stat().st_size)


if __name__ == "__main__":
    main()
