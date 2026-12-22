"""공식 의약품 목록에서 OCR 결과와 비슷한 제품 후보를 찾는다.

후보는 화면에 보여 주기만 한다. OCR 결과를 후보 이름으로 자동으로 바꾸지 않는다.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "drugs.sqlite3"
UNITS = [("마이크로그램", "μg"), ("밀리그램", "mg"), ("밀리그람", "mg"), ("미리그람", "mg"), ("밀리리터", "ml"),
         ("그램", "g"), ("퍼센트", "%"), ("ug", "μg"), ("mcg", "μg")]


def normalize(text: str) -> str:
    """비교용 정규화: 공백·괄호 설명을 없애고 단위 표기를 통일한다. 숫자와 소수점은 건드리지 않는다."""
    t = unicodedata.normalize("NFKC", text).lower().replace("µ", "μ")
    t = re.sub(r"\([^)]*\)?", "", t)
    for a, b in UNITS:
        t = t.replace(a, b)
    return re.sub(r"[^0-9a-z가-힣.%/μ]", "", t)


def numbers(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\d+(?:\.\d+)?", normalize(text)))


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


class DrugIndex:
    """글자 2-gram 역색인으로 후보를 추린 뒤 편집 거리로 정렬한다."""

    def __init__(self, path: Path = DB_PATH):
        self.rows: list[dict] = []
        self.grams: dict[str, list[int]] = defaultdict(list)
        if not Path(path).exists():
            return
        con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        for i, r in enumerate(con.execute("SELECT * FROM drugs")):
            self.rows.append(dict(r))
            for g in self._grams(r["norm"]):
                self.grams[g].append(i)
        con.close()

    @staticmethod
    def _grams(t: str) -> set[str]:
        t = f"^{t}"
        return {t[i:i + 2] for i in range(len(t) - 1)}

    def search(self, query: str, limit: int = 5, min_score: float = 0.5) -> list[dict]:
        q = normalize(query)
        if len(q) < 2:
            return []
        hits: Counter[int] = Counter()
        for g in self._grams(q):
            hits.update(self.grams.get(g, ()))
        out = []
        for i, _ in hits.most_common(400):
            r = self.rows[i]
            n = r["norm"]
            score = 1 - edit_distance(q, n) / max(len(q), len(n))
            if n.startswith(q):  # 검색창에 앞부분만 입력한 경우
                score = max(score, 0.75 + 0.2 * len(q) / len(n))
            if score >= min_score:
                out.append((score - (0.03 if r["cancelled"] else 0), i))
        out.sort(key=lambda x: (-x[0], len(self.rows[x[1]]["norm"])))
        return [{**{k: self.rows[i][k] for k in ("name", "company", "spec", "form", "kind", "item_code", "atc", "look", "effect")},
                 "cancelled": bool(self.rows[i]["cancelled"]), "score": round(s, 3),
                 "same_numbers": numbers(query) == numbers(self.rows[i]["name"])} for s, i in out[:limit]]
