"""심평원 의약품 표준코드 CSV로 앱에서 쓰는 의약품 검색 DB(data/drugs.sqlite3)를 만든다.

원본: 건강보험심사평가원_약가마스터_의약품표준코드 (공공누리 제1유형, 출처표시)
https://www.data.go.kr/data/15067462/fileData.do

선택 자료: 식약처 식의약데이터포털의 낱알식별정보·e약은요 CSV/ZIP을 data/raw/drug/mfds/ 에 넣으면
모양·색, 효능 문구를 함께 넣는다. 이 자료는 신청자 정보를 입력해야 받을 수 있어 자동으로 받지 않는다.
"""
from __future__ import annotations

import csv
import io
import re
import sqlite3
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ocr.drugs import normalize  # noqa: E402

RAW = ROOT / "data" / "raw" / "drug" / "hira_standard_code.csv"
MFDS = ROOT / "data" / "raw" / "drug" / "mfds"
OUT = ROOT / "data" / "drugs.sqlite3"
API = ("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do?publicDataPk=15067462"
       "&publicDataDetailPk=uddi:809646c2-7da2-4073-b23f-b0eeff3904d0&fileDetailSn=1")


def download() -> None:
    if RAW.exists():
        return
    RAW.parent.mkdir(parents=True, exist_ok=True)
    ua = {"User-Agent": "Mozilla/5.0"}
    meta = urllib.request.urlopen(urllib.request.Request(API, headers=ua), timeout=60).read().decode("utf-8")
    file_id = re.search(r'"atchFileId":"(FILE_\w+)"', meta).group(1)
    url = f"https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={file_id}&fileDetailSn=1"
    RAW.write_bytes(urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=300).read())


def mfds_rows():
    if not MFDS.exists():
        return
    for f in sorted(MFDS.rglob("*")):
        blobs = []
        if f.suffix.lower() == ".zip":
            with zipfile.ZipFile(f) as z:
                blobs = [z.read(n) for n in z.namelist() if n.lower().endswith(".csv")]
        elif f.suffix.lower() == ".csv":
            blobs = [f.read_bytes()]
        for b in blobs:
            for enc in ("utf-8-sig", "cp949"):
                try:
                    yield from csv.DictReader(io.StringIO(b.decode(enc)))
                    break
                except UnicodeDecodeError:
                    continue


def pick(row: dict, *names: str) -> str:
    for n in names:
        if row.get(n):
            return row[n].strip()
    return ""


def main() -> None:
    download()
    tmp = OUT.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("""
        CREATE TABLE drugs(id INTEGER PRIMARY KEY, name TEXT UNIQUE, norm TEXT, company TEXT, spec TEXT, form TEXT,
                           kind TEXT, item_code TEXT, atc TEXT, cancelled TEXT, look TEXT, effect TEXT);
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    """)
    n = 0
    with open(RAW, encoding="cp949", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            kind = r["전문일반구분"]
            if not (kind.startswith("전문") or kind == "일반의약품"):
                continue
            name = r["한글상품명"].strip()
            form = r["제형구분"] if "\ufffd" not in r["제형구분"] else ""
            db.execute(
                "INSERT INTO drugs(name,norm,company,spec,form,kind,item_code,atc,cancelled) VALUES(?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET form=CASE WHEN form='' THEN excluded.form ELSE form END, "
                "cancelled=CASE WHEN excluded.cancelled='' THEN '' ELSE cancelled END",
                (name, normalize(name), r["업체명"], r["약품규격"], form, kind, r["품목기준코드"],
                 r["국제표준코드(ATC코드)"], r["취소일자"]))
            n += 1
    looks = 0
    for r in mfds_rows() or []:
        code = pick(r, "품목일련번호", "품목기준코드", "ITEM_SEQ")
        shape = " ".join(x for x in (pick(r, "색상앞", "색깔(앞)", "COLOR_CLASS1"), pick(r, "의약품제형", "모양", "DRUG_SHAPE")) if x)
        effect = pick(r, "이 약의 효능은 무엇입니까?", "efcyQesitm", "문항1(효능)")
        if code and (shape or effect):
            looks += db.execute("UPDATE drugs SET look=COALESCE(NULLIF(?,''),look), effect=COALESCE(NULLIF(?,''),effect) "
                                "WHERE item_code=?", (shape, effect, code)).rowcount
    db.execute("CREATE INDEX ix_norm ON drugs(norm)")
    count = db.execute("SELECT COUNT(*) FROM drugs").fetchone()[0]
    db.executemany("INSERT INTO meta VALUES(?,?)", [
        ("source", "건강보험심사평가원_약가마스터_의약품표준코드 (공공누리 제1유형)"),
        ("source_url", "https://www.data.go.kr/data/15067462/fileData.do"),
        ("as_of", "2026-11-30"), ("rows", str(count)), ("look_rows", str(looks))])
    db.commit()
    db.close()
    tmp.replace(OUT)
    print(f"원본 {n}행 → 제품 {count}개, 식약처 낱알/e약은요 연결 {looks}개 → {OUT}")


if __name__ == "__main__":
    main()
