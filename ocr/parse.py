"""OCR 결과(글자 줄 + 위치)에서 약 이름, 1회량, 1일 횟수, 일수를 뽑는다.

원칙
- 사진에서 읽은 글자만 값이 된다. 못 읽으면 None(status=missing)으로 두고 기본값을 채우지 않는다.
- 숫자처럼 생긴 글자(l, O 등)를 숫자로 고쳐 넣지 않는다. 원문을 보여 주고 사용자가 입력하게 한다.
- status=ok 는 '또렷하게 읽혔다'는 뜻일 뿐이고, 저장은 항상 사용자가 원본과 대조한 뒤에 한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .drugs import DrugIndex, glyph_distance, numbers
from .engine import Line

CHECK_CONF = 0.90       # 값이 든 줄의 최소 글자 확률이 이보다 낮으면 확인 요청 (검증 세트로 정함)
MAX_TIMES, MAX_DAYS = 6, 180

HEADERS = {
    "name": ["약품명", "의약품명", "약품명/효능", "처방의약품의명칭", "처방의약품명", "처방의약품", "제품명", "약이름", "약명"],
    "amount": ["투약량", "1회투약량", "1회투여량", "1회량", "1회용량", "투여량"],
    "times": ["횟수", "1일투여횟수", "1일투약횟수", "1일횟수", "투여횟수", "투약횟수"],
    "days": ["일수", "총투약일수", "투약일수", "총일수", "투여일수", "총투여일수"],
}
OTHER_HEADERS = ["약효", "효능", "효능효과", "복약안내", "주의사항", "금액", "단가"]
STOP = re.compile(r"총액|부담금|합계|수납|영수|사업자|전화|TEL|약국|조제일|환자|성명|주의하|보관하|상의하|복용하세요|문의하|님$|가상|일반의약품|전문의약품|용법|용량$|효능|내\s*복\s*약|복약\s*안내|약봉투", re.I)
FORM = re.compile(r"정(?![가-힣])|정\d|캡슐|시럽|과립|현탁|연질|서방|산(?![가-힣])|환(?![가-힣])|액(?![가-힣])|크림|연고|패취|주(?![가-힣])|탕|\d\s*(?:mg|g|ml|μg|mcg|밀리그[램람])", re.I)
# 약 이름 아래에 적히는 효능 문구와, 이름 자리에 올 수 없는 짧은 용량 표기
NOT_NAME = re.compile(r"[가-힣]\s*(?:는|은|한|인|주는|위한)\s*약$|(?:소염|진통|해열|항생|소화|이뇨|진해|거담|제산|항히스타민)제$|(?:치료|조절|억제|이완)(?:제|약)$|(?:증상|통증|가래|기침)\s*완화$|^\d+(?:\.\d+)?\s*\D{1,3}$")
UNIT = r"정|캡슐|포|알|mL|ml|cc|방울|환|개|병|스푼"
NUM = r"\d+(?:\.\d+)?"
RE_AMOUNT = re.compile(rf"(?<![\d.])({NUM}|반)\s*({UNIT})(?=\s*(?:씩|[,/·]|$|\s))", re.I)
RE_TIMES = [re.compile(r"(?:1\s*일|하루에?|매일)\s*(\d{1,2})\s*[회번]"), re.compile(r"(?<!\d)(\d{1,2})\s*회(?=\s*,?\s*\d{1,3}\s*일)")]
RE_DAYS = re.compile(r"(?<![\d.])(\d{1,3})\s*일\s*(?:분|간|치)")
UNIT_CELL = {"times": re.compile(r"\d{1,2}\s*[회번]"), "days": re.compile(r"\d{1,3}\s*일\s*[분간치]?"), "amount": re.compile(rf"(?:{NUM}|반)\s*(?:{UNIT})", re.I)}
LOOSE = {"times": r"([1-9])\s*[가-힣]", "days": r"([1-9]\d?)\s*[가-힣]{1,2}", "amount": r"((?:[1-9]\d?|0)(?:\.\d+)?)\s*[가-힣]{1,2}"}
PRICE = re.compile(r"[\d,.\s]+원|\d{1,3}(?:,\d{3})+")
KO_NUM = {"한": 1, "두": 2, "세": 3, "네": 4}
RE_TIMES_KO = re.compile(r"(?:1\s*일|하루에?)\s*(한|두|세|네)\s*번")


@dataclass
class Cell:
    line: Line
    x0: float
    x1: float
    y: float
    h: float

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def text(self):
        return self.line.text.strip()


class Slope:
    """원근 때문에 위치마다 조금씩 다른 글줄 기울기를 1차식으로 맞춘다."""

    def __init__(self, lines: list[Line]):
        pts, val, wt = [], [], []
        for l in lines:
            q = l.quad
            top, bot = q[1] - q[0], q[2] - q[3]
            w = float(np.linalg.norm(top))
            if w > 3 * l.height and top[0] > 0 and bot[0] > 0:
                c = q.mean(0)
                pts.append([1, c[0] / 1000, c[1] / 1000])
                val.append((top[1] / top[0] + bot[1] / bot[0]) / 2)
                wt.append(w)
        self.k = np.zeros(3)
        if len(pts) >= 4:
            A, b, w = np.array(pts), np.array(val), np.sqrt(np.array(wt))
            keep = np.abs(b - np.median(b)) < 0.12
            for _ in range(2):
                self.k = np.linalg.lstsq(A[keep] * w[keep, None], b[keep] * w[keep], rcond=None)[0]
                err = np.abs(A @ self.k - b)
                keep = err < max(0.012, 2.5 * np.median(err))
        elif val:
            self.k[0] = np.median(val)

    def at(self, x: float, y: float) -> float:
        return float(self.k @ [1, x / 1000, y / 1000])

    def y_on(self, x: float, y: float, x2: float) -> float:
        """(x, y)를 지나는 글줄이 x2에서 갖는 y."""
        return y + self.at((x + x2) / 2, y) * (x2 - x)


def _key(t: str) -> str:
    return re.sub(r"[\s·:()\[\]|]", "", t)


SURE, FUZZY = 0.23, 0.45    # 머리글 하나만 보고 믿는 거리, 같은 줄에 확실한 머리글이 있을 때 받아들이는 거리


@lru_cache(4096)
def header_match(text: str) -> tuple[str | None, float]:
    """가장 비슷한 머리글의 뜻과 거리(글자당 0~1). 뜻이 다른 머리글과 비슷하게 가까우면 정하지 않는다."""
    t = _key(text)
    if not 2 <= len(t) <= 10:
        return None, 1.0
    best = {k: min(glyph_distance(t, w) / max(len(w), len(t)) for w in words) for k, words in (*HEADERS.items(), ("other", OTHER_HEADERS))}
    kind = min(best, key=best.get)
    second = min(v for k, v in best.items() if k != kind)
    return (kind, best[kind]) if best[kind] == 0 or second - best[kind] >= 0.1 else (None, 1.0)


def header_kind(text: str) -> str | None:
    kind, d = header_match(text)
    return kind if d <= (SURE if len(_key(text)) > 2 else 0.17) else None


def field(value, raw="", line: Line | None = None, ok=True, reason="", source="label"):
    status = "missing" if value is None else ("ok" if ok else "check")
    return {"value": value, "raw": raw, "conf": round(line.min_conf, 3) if line else None, "status": status, "reason": reason,
            "source": source if value is not None else None,
            "box": [[round(float(a), 1) for a in p] for p in line.quad] if line is not None else None}


def digit_conf(line: Line, start: int, end: int) -> float:
    """해당 구간 글자들의 최저 확률. 글자 수가 안 맞으면 줄 전체의 최저값을 쓴다."""
    cs = line.char_confs
    return min(cs[start:end]) if len(cs) == len(line.text) and end > start else line.min_conf


def read_number(line: Line, m: re.Match, group: int, lo: float, hi: float, integer=True):
    raw = m.group(group)
    v = KO_NUM.get(raw) or (0.5 if raw == "반" else (int(raw) if integer else float(raw)))
    conf = digit_conf(line, m.start(group), m.end(group))
    if not lo <= v <= hi:
        return field(v, line.text, line, False, "평소와 다른 숫자예요")
    return field(v, line.text, line, conf >= CHECK_CONF, "" if conf >= CHECK_CONF else "글자가 흐려요")


def from_usage(line: Line) -> dict:
    """'1회 1정씩 1일 3회 7일분' 같은 문장에서 라벨이 붙은 숫자만 읽는다."""
    out, t = {}, line.text
    for rx in (*RE_TIMES, RE_TIMES_KO):
        if m := rx.search(t):
            out["times"] = read_number(line, m, 1, 1, MAX_TIMES)
            break
    if m := RE_DAYS.search(t):
        out["days"] = read_number(line, m, 1, 1, MAX_DAYS)
    if m := RE_AMOUNT.search(t):
        out["amount"] = read_number(line, m, 1, 0.1, 100, integer=False)
        out["unit"] = m.group(2)
    return out


def from_cell(kind: str, cell: Cell) -> dict:
    pat = {"times": r"(\d{1,2})\s*[회번]?", "days": r"(\d{1,3})\s*일?\s*[분간치]?", "amount": rf"({NUM}|반)\s*({UNIT})?"}[kind]
    m = re.fullmatch(pat, cell.text, re.I)
    if m and re.match(r"0\d", m.group(1)):  # '05정'은 소수점을 놓친 '0.5정'일 수 있다
        m = None
    if not m and not any(rx.fullmatch(cell.text) for rx in UNIT_CELL.values()):  # 숫자는 읽었고 단위만 흐린 칸: 1캠슐, 3히
        loose = re.fullmatch(LOOSE[kind], cell.text)
        if loose and float(loose[1]) > 0:
            return {kind: field(float(loose[1]) if kind == "amount" else int(loose[1]), cell.text, cell.line, False, "단위가 흐려요")}
    if not m:
        return {kind: field(None, cell.text, cell.line, reason="숫자를 읽지 못했어요")}
    if kind == "amount":
        return {"amount": read_number(cell.line, m, 1, 0.1, 100, False), "unit": m.group(2)}
    return {kind: read_number(cell.line, m, 1, 1, MAX_TIMES if kind == "times" else MAX_DAYS)}


def _inside(name: str) -> str:
    """괄호 안의 성분명. 닫는 괄호를 놓친 경우도 읽은 데까지 돌려준다."""
    return re.sub(r"\s", "", name.partition("(")[2].rstrip(") "))


def ask_all(parsed: dict, reason: str) -> dict:
    """사진이 흐리면 또렷해 보이는 값도 믿지 않고 모두 확인을 받는다."""
    for m in (*parsed["medications"], parsed["common"]):
        for f in m.values():
            if isinstance(f, dict) and f.get("status") == "ok":
                f.update(status="check", reason=reason)
    return parsed


class Parser:
    def __init__(self, drugs: DrugIndex | None = None):
        self.drugs = drugs or DrugIndex()

    def __call__(self, lines: list[Line]) -> dict:
        slope = Slope(lines)
        cells = [Cell(l, float(l.quad[[0, 3], 0].mean()), float(l.quad[[1, 2], 0].mean()), float(l.quad[:, 1].mean()), l.height) for l in lines]
        meds = self._table(cells, slope) or self._cards(cells, slope)
        common = self._common(cells, meds)
        for m in meds:
            self._check_name(m)
            for k in ("times", "days", "amount"):
                m.setdefault(k, field(None))
            m.setdefault("unit", None)
        warnings = []
        if not meds:
            warnings.append("약 이름을 찾지 못했어요. 직접 입력해 주세요.")
        return {"medications": meds, "common": common, "warnings": warnings}

    # ── 표 ──────────────────────────────────────────────
    def _header_row(self, cells: list[Cell], slope: Slope) -> tuple[Cell | None, dict[str, Cell], set[str]]:
        """같은 글줄에 놓인 머리글을 모은다. 확실한 것이 둘 이상이면 같은 줄의 흐린 머리글도 받아들인다."""
        heads = [(c, *header_match(c.text)) for c in cells]
        sure = [(c, k) for c, k, _ in heads if k and k != "other" and header_kind(c.text)]
        best: tuple = (0, None, {}, set())
        for c, _ in sure:
            row = [(c2, k2, d2) for c2, k2, d2 in heads if k2 and d2 <= FUZZY and abs(slope.y_on(c.cx, c.y, c2.cx) - c2.y) < 0.9 * max(c.h, c2.h)]
            certain = {k2 for c2, k2, _ in row if k2 != "other" and header_kind(c2.text)}
            if len(certain) < 2:
                row = [r for r in row if header_kind(r[0].text)]
            cols: dict[str, Cell] = {}
            weak, name = set(), None
            for c2, k2, d2 in sorted(row, key=lambda r: r[2]):
                if k2 == "name":
                    name = name or c2
                elif k2 == "other":
                    cols[f"other{c2.x0:.0f}"] = c2
                elif k2 not in cols:
                    cols[k2] = c2
                    if not header_kind(c2.text):
                        weak.add(k2)
            if name:
                cols = {k: v for k, v in cols.items() if v.x0 > name.x0}
            score = sum(not k.startswith("other") for k in cols) + bool(name)
            if score > best[0]:
                best = (score, name, cols, weak)
        return best[1:] if best[0] >= 2 and any(not k.startswith("other") for k in best[2]) else (None, {}, set())

    def _table(self, cells: list[Cell], slope: Slope) -> list[dict]:
        name_head, heads, weak = self._header_row(cells, slope)
        cols = {k: c.cx for k, c in heads.items()}
        ref = name_head or next(iter(heads.values()), None)
        body = [c for c in cells if not ref or c.y > slope.y_on(ref.cx, ref.y, c.cx) + 0.6 * ref.h]
        # 머리글을 못 읽은 열은 칸 안에 단위가 적혀 있을 때만(3회, 5일, 1정) 뜻을 정한다
        for kind, rx in UNIT_CELL.items():
            xs = [c.cx for c in body if rx.fullmatch(c.text)]
            if kind not in cols and len(xs) >= (1 if heads else 2):
                x = float(np.median(xs))
                if all(abs(x - v) > 1.5 * body[0].h for v in cols.values()):
                    cols[kind] = x
        kinds = [k for k in cols if not k.startswith("other")]
        if len(kinds) + bool(name_head) < 2:
            return []
        gap = min([abs(a - b) for a in cols.values() for b in cols.values() if a != b] or [160])
        first_col = min(cols.values()) - 0.5 * gap
        base_x = name_head.cx if name_head else first_col / 2
        # 숫자 칸이 옆에 있는 줄만 약 이름으로 본다
        meds, last_y = [], ref.y if ref else 0
        for c in sorted(body, key=lambda c: slope.y_on(c.cx, c.y, base_x)):
            if c.x0 > first_col or (name_head and c.x0 < name_head.x0 - 3.5 * name_head.h) or header_kind(c.text):
                continue
            row, dist = {}, {}
            for v in body:
                if v is c or v.x0 < c.x1 - 0.2 * c.h or PRICE.fullmatch(v.text):
                    continue
                dy = abs(slope.y_on(c.cx, c.y, v.cx) - v.y)
                kind = min(cols, key=lambda k: abs(cols[k] - v.cx))
                if dy < 0.62 * max(c.h, v.h) and abs(cols[kind] - v.cx) < 0.55 * gap and dy < dist.get(kind, 1e9):
                    row[kind], dist[kind] = v, dy
            vals = {k: v for k, v in row.items() if not k.startswith("other")}
            if not vals or not any(re.search(r"\d", v.text) for v in vals.values()):
                continue
            y_here = slope.y_on(c.cx, c.y, base_x)
            if meds and y_here - last_y > 6 * c.h:
                break
            if STOP.search(c.text) and not FORM.search(c.text) or re.fullmatch(r"[\d,.\s원]+", c.text):
                continue
            if NOT_NAME.search(c.text):
                continue
            last_y = y_here
            for k, v in row.items():  # 원근으로 열이 비스듬하면 아래로 갈수록 기준 위치도 옮긴다
                cols[k] = 0.4 * cols[k] + 0.6 * v.cx
            med = {"name": self._name(c.line)}
            for k in kinds:
                got = from_cell(k, vals[k]) if k in vals else {k: field(None, reason="칸을 읽지 못했어요")}
                if k in weak and got[k]["status"] == "ok" and not UNIT_CELL[k].fullmatch(vals[k].text):
                    got[k].update(status="check", reason="열 제목이 흐려요")
                med.update(got)
            meds.append(med)
        return meds

    # ── 약마다 한 칸씩 적힌 봉투, 포장 ─────────────────────
    def _cards(self, cells: list[Cell], slope: Slope) -> list[dict]:
        usage = [(c, from_usage(c.line)) for c in cells]
        usage = [(c, u) for c, u in usage if u and not self._is_name(c, strict=True)]
        names = [c for c in cells if self._is_name(c) and all(c is not u for u, _ in usage)]
        meds: list[tuple[Cell, dict]] = []
        for c, u in sorted(usage, key=lambda x: x[0].y):
            above = [n for n in names if 0 < c.y - slope.y_on(n.cx, n.y, c.cx) and n.x0 - 2 * n.h < c.x0 + (c.y - n.y) * 0.2 < n.x1 + 2 * n.h]
            if not above:
                continue
            n = max(above, key=lambda n: n.y)
            hit = next((m for k, m in meds if k is n), None)
            if hit is None:
                hit = {"name": self._name(n.line)}
                meds.append((n, hit))
            for k, v in u.items():
                hit.setdefault(k, v)
        if not usage:  # 용법이 전혀 없으면 이름만이라도 보여 준다
            meds = [(n, {"name": self._name(n.line)}) for n in names]
        meds.sort(key=lambda m: (round(m[0].y / (3 * m[0].h)), m[0].x0))
        return [m for _, m in meds]

    def _is_name(self, c: Cell, strict=False) -> bool:
        t = c.text
        if len(_key(t)) < 2 or STOP.search(t) or header_kind(t) or not re.search(r"[가-힣A-Za-z]{2}", t) or NOT_NAME.search(t):
            return False
        if RE_DAYS.search(t) or any(r.search(t) for r in RE_TIMES) or re.search(r"\s\S+\s\S+\s", t):
            return False
        hit = self.drugs.search(t, 1, 0.6)
        score = hit[0]["score"] if hit else 0
        return score >= 0.85 or (not strict and bool(FORM.search(t)) and score >= 0.6)

    @staticmethod
    def _name(line: Line) -> dict:
        t = re.sub(r"^[\s•·*\-\d]{1,3}[.)]\s*|^[•·*]\s*", "", line.text).strip()
        return field(t, line.text, line, line.min_conf >= CHECK_CONF, "" if line.min_conf >= CHECK_CONF else "글자가 흐려요")

    def _check_name(self, m: dict) -> None:
        f = m["name"]
        f["candidates"] = self.drugs.search(f["value"], 5, 0.5)
        top = f["candidates"][0] if f["candidates"] else None
        if not top or top["score"] < 0.97:
            if f["status"] == "ok":
                f.update(status="check", reason="공식 목록에 똑같은 이름이 없어요")
        elif (inner := _inside(f["value"])) and all(inner not in _inside(c["name"]) for c in f["candidates"]):
            if f["status"] == "ok":
                f.update(status="check", reason="괄호 안 글자를 확인해 주세요")
        elif numbers(f["value"]) and not top["same_numbers"]:
            f.update(status="check", reason="함량 숫자를 확인해 주세요")

    # ── 봉투 앞면의 공통 표기 ──────────────────────────────
    @staticmethod
    def _common(cells: list[Cell], meds: list[dict]) -> dict:
        used = {id(m[k]["box"]) for m in meds for k in m if isinstance(m[k], dict)}
        found: dict[str, list[dict]] = {"times": [], "days": []}
        own = {m[k]["raw"] for m in meds for k in ("times", "days") if k in m}
        for c in cells:
            if c.text in own or id(c.line) in used:
                continue
            for k, v in from_usage(c.line).items():
                if k in found:
                    found[k].append(v)
        out = {}
        for k, vs in found.items():
            vals = {v["value"] for v in vs}
            out[k] = vs[0] if len(vals) == 1 else field(None, " / ".join(v["raw"] for v in vs), reason="서로 다른 숫자가 보여요" if vals else "")
        return out
