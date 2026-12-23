"""비식별 합성 약봉투 생성기.

- 양식(layout), 글꼴, 약 이름을 먼저 train/val/test로 나눈 뒤 렌더링한다. 같은 양식·글꼴·이름은 섞이지 않는다.
- 사람 이름, 약국, 전화번호는 모두 가상이며 모든 장에 '가상 샘플' 문구를 넣는다.
- 결과: images/*.jpg 와 labels.jsonl (글자 줄별 사각형·전사·역할, 필드 정답, 촬영 조건)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
FONTS = ROOT / "data" / "fonts"
LAYOUTS = {"train": ["lined_table", "cards", "front_only", "receipt"], "val": ["photo_table"],
           "test": ["two_column", "reordered_table", "package"]}
CONDITIONS = ["clean", "rotate", "perspective", "shadow", "glare", "blur", "lowres", "crumple", "mixed"]
EFFECTS = ["해열, 진통, 소염제", "위산분비 억제제", "혈압을 낮추는 약", "콜레스테롤을 낮추는 약", "기침, 가래 완화", "알레르기 증상 완화",
           "세균 감염 치료제", "혈당을 낮추는 약", "위장운동 조절제", "근육 이완제", "소화를 돕는 약", "어지러움 완화"]
CAUTIONS = ["졸릴 수 있으니 운전에 주의하세요.", "충분한 물과 함께 복용하세요.", "이상 증상이 있으면 약사와 상의하세요.",
            "직사광선을 피해 실온에 보관하세요.", "어린이 손이 닿지 않는 곳에 두세요.", "씹거나 부수지 말고 삼켜서 복용하세요."]
PEOPLE = ["김가상", "이견본", "박예시", "최시험", "정샘플", "한모의"]
PHARMACY = ["가상약국", "견본온누리약국", "예시중앙약국", "샘플종로약국", "테스트건강약국"]


def split_of(name: str) -> str:
    """제품명 앞부분(함량·제형 제외)의 해시로 나눠 '○○정5mg'과 '○○정10mg'이 같은 쪽에 가게 한다."""
    stem = re.split(r"\d|정|캡슐|시럽|\(", name)[0] or name
    h = int(hashlib.md5(stem.encode()).hexdigest(), 16) % 100
    return "train" if h < 80 else "val" if h < 90 else "test"


@lru_cache(maxsize=3)
def drug_names(split: str) -> list[str]:
    con = sqlite3.connect(ROOT / "data" / "drugs.sqlite3")
    rows = con.execute("SELECT name FROM drugs WHERE cancelled='' AND name NOT LIKE '%수출%' AND name NOT LIKE '%주사%' "
                       "AND (name LIKE '%정%' OR name LIKE '%캡슐%' OR name LIKE '%시럽%' OR name LIKE '%과립%' OR name LIKE '%산%') "
                       "ORDER BY name").fetchall()
    return [r[0] for r in rows if 3 <= len(r[0]) <= 30 and split_of(r[0]) == split]


@lru_cache(maxsize=512)
def font(path: str, size: int, bold: bool = False):
    f = ImageFont.truetype(path, size)
    if "wght" in path:
        f.set_variation_by_axes([700 if bold else 400])
    return f


@lru_cache(maxsize=64)
def glyphs(path: str) -> frozenset[int]:
    from fontTools.ttLib import TTFont
    return frozenset(TTFont(path, lazy=True).getBestCmap())


def covers(path: str, s: str) -> bool:
    return all(ord(c) in glyphs(path) for c in s if c != " ")


def shorten_units(name: str, rng: random.Random) -> str:
    """약국 프로그램은 제품명의 단위를 mg처럼 줄이거나 괄호 성분명을 빼고 찍는 경우가 많다."""
    if rng.random() < 0.7:
        name = re.sub(r"\(.*", "", name)
    if rng.random() < 0.75:
        for a, b in (("마이크로그램", "μg"), ("밀리그램", "mg"), ("밀리그람", "mg"), ("밀리리터", "mL")):
            name = name.replace(a, b)
    return name.strip()


class Page:
    def __init__(self, w: int, h: int, bg, fonts: list[str], rng: random.Random):
        self.im = Image.new("RGB", (w, h), bg)
        self.d = ImageDraw.Draw(self.im)
        self.rng, self.fonts, self.lines = rng, fonts, []
        self.face = rng.choice(fonts)

    def face_for(self, s: str) -> str:
        return self.face if covers(self.face, s) else next(f for f in self.fonts if covers(f, s))

    def text(self, x, y, s, size, role="etc", fill=(25, 25, 30), bold=False, anchor="la"):
        face = self.face_for(s)  # 글리프가 없어 네모로 찍히면 정답과 그림이 달라진다
        f = font(face, size, bold)
        box = self.d.textbbox((x, y), s, font=f, anchor=anchor)
        self.d.text((x, y), s, font=f, fill=fill, anchor=anchor)
        x0, y0, x1, y1 = box
        self.lines.append({"text": s, "role": role, "quad": [[x0 - 3, y0 - 3], [x1 + 3, y0 - 3], [x1 + 3, y1 + 3], [x0 - 3, y1 + 3]]})
        return x1

    def fit(self, x, y, s, size, width, **kw):
        while size > 13 and font(self.face_for(s), size, kw.get("bold", False)).getlength(s) > width:
            size -= 1
        return self.text(x, y, s, size, **kw)


def make_meds(split: str, n: int, rng: random.Random) -> list[dict]:
    meds = []
    common = (rng.choice([1, 2, 2, 3, 3, 3]), rng.choice([2, 3, 3, 4, 5, 5, 7, 7, 10, 14, 28, 30, 60, 90]))
    faces = [str(f) for f in sorted((FONTS / split).glob("*.ttf"))]
    while len(meds) < n:
        name = rng.choice(drug_names(split))
        shown = shorten_units(name, rng)
        if not any(covers(f, shown) for f in faces) or any(m["official"] == name for m in meds):
            continue
        liquid, powder = "시럽" in name or "액" in name, "과립" in name or name.endswith("산")
        amount = rng.choice(["5", "10", "15", "2.5", "7.5"]) if liquid else rng.choice(["1", "1", "1", "1", "2", "0.5", "0.25", "1.5"])
        unit = "mL" if liquid else "포" if powder else "캡슐" if "캡슐" in name else "정"
        times, days = common if rng.random() < 0.75 else (rng.choice([1, 2, 3, 4]), rng.choice([3, 5, 7, 14, 30]))
        meds.append({"name": shown, "official": name, "amount": amount, "unit": unit, "times": times, "days": days})
    return meds


def header(p: Page, w: int, rng: random.Random, y: int = 40) -> int:
    ink = rng.choice([(20, 60, 150), (15, 95, 70), (30, 30, 35), (150, 40, 60)])
    p.text(w // 2, y, rng.choice(["내 복 약", "복약 안내", "처방조제 약봉투", "내복약"]), 54, fill=ink, bold=True, anchor="ma")
    p.text(60, y + 90, f"{rng.choice(PEOPLE)} 님", 38, bold=True)
    p.text(w - 60, y + 96, f"조제일자 2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}", 26, anchor="ra")
    p.text(60, y + 146, "※ 테스트용 가상 샘플 (실제 처방 아님)", 22, fill=(120, 60, 60))
    return y + 200


def footer(p: Page, w: int, h: int, rng: random.Random):
    p.text(60, h - 110, rng.choice(PHARMACY), 32, bold=True)
    p.text(60, h - 64, "TEL 000-0000-0000", 24)
    p.text(w - 60, h - 64, "약은 약사에게 문의하세요", 22, anchor="ra")


def amount_text(m, rng, plain=False):
    if plain:
        return rng.choice([m["amount"], f"{float(m['amount']):.2f}", f"{float(m['amount']):.1f}"]) if "." not in m["amount"] else m["amount"]
    return f"{m['amount']}{m['unit']}"


def table(p, meds, rng, x0, y, cols, head_h=54, row_h=64, line=(120, 130, 150), shade=None, size=26, lined=True, effect=False):
    """cols: (키, 제목, 너비) 목록. 제목으로만 열의 뜻을 알 수 있다."""
    xs = [x0]
    for _, _, cw in cols:
        xs.append(xs[-1] + cw)
    if shade:
        p.d.rectangle([x0, y, xs[-1], y + head_h], fill=shade)
    for (key, title, cw), x in zip(cols, xs):
        if key == "name":
            p.text(x + 12, y + head_h // 2, title, size - 2, role="head", bold=True, anchor="lm")
        else:
            p.fit(x + cw // 2, y + head_h // 2, title, size - 3, cw - 8, role="head", bold=True, anchor="mm")
    unit_style = rng.random() < 0.5
    top, y = y, y + head_h
    for i, m in enumerate(meds):
        if shade and i % 2:
            p.d.rectangle([x0, y, xs[-1], y + row_h], fill=tuple(min(255, c + 22) for c in shade))
        for (key, _, cw), x in zip(cols, xs):
            cy = y + (row_h // 2 if not effect else 26)
            if key == "name":
                p.fit(x + 12, cy, m["name"], size, cw - 20, role="name", anchor="lm", bold=rng.random() < 0.3)
                if effect:
                    p.text(x + 12, cy + 34, rng.choice(EFFECTS), size - 7, anchor="lm", fill=(90, 90, 100))
            elif key == "effect":
                p.fit(x + 8, cy, rng.choice(EFFECTS), size - 6, cw - 12, anchor="lm", fill=(80, 80, 90))
            else:
                s = {"amount": amount_text(m, rng, plain=not unit_style), "times": f"{m['times']}회" if unit_style else str(m["times"]),
                     "days": f"{m['days']}일" if unit_style else str(m["days"])}[key]
                p.text(x + cw // 2, cy, s, size, role=key, anchor="mm")
        y += row_h
        if lined:
            p.d.line([x0, y, xs[-1], y], fill=line, width=1)
    if lined:
        p.d.rectangle([x0, top, xs[-1], y], outline=line, width=2)
        for x in xs[1:-1]:
            p.d.line([x, top, x, y], fill=line, width=1)
    return y


def cautions(p, y, rng, n=3, x=60, size=22):
    for c in rng.sample(CAUTIONS, n):
        p.text(x, y, "• " + c if rng.random() < 0.5 else c, size, fill=(70, 70, 80))
        y += size + 16
    return y


def render(layout: str, split: str, rng: random.Random):
    fonts = [str(f) for f in sorted((FONTS / split).glob("*.ttf"))]
    bg = rng.choice([(255, 255, 255), (253, 251, 244), (240, 247, 255), (244, 252, 246), (255, 246, 246)])
    if layout == "lined_table":
        w, h, meds = 1200, 1500, make_meds(split, rng.randint(2, 6), rng)
        p = Page(w, h, bg, fonts, rng)
        y = header(p, w, rng)
        heads = rng.choice([("약품명", "투약량", "횟수", "일수"), ("약품명", "1회투약량", "1일투여횟수", "총투약일수"), ("의약품명", "1회량", "횟수", "일수")])
        y = table(p, meds, rng, 60, y + 20, [("name", heads[0], 600), ("amount", heads[1], 160), ("times", heads[2], 160), ("days", heads[3], 160)],
                  row_h=rng.randint(56, 80), size=rng.randint(24, 30))
        cautions(p, y + 50, rng)
        footer(p, w, h, rng)
    elif layout == "cards":
        w, h, meds = 1150, 1600, make_meds(split, rng.randint(1, 5), rng)
        p = Page(w, h, bg, fonts, rng)
        y = header(p, w, rng) + 20
        for m in meds:
            p.d.rounded_rectangle([50, y, w - 50, y + 190], 16, outline=(150, 165, 200), width=2)
            p.fit(80, y + 24, m["name"], 36, w - 180, role="name", bold=True)
            s = rng.choice(["1회 {a}씩 1일 {t}회 {d}일분", "1회 {a} / 1일 {t}회 / {d}일분", "1일 {t}회, 1회 {a}씩, {d}일간", "하루 {t}번 {a}씩 {d}일분"])
            p.text(80, y + 84, s.format(a=amount_text(m, rng), t=m["times"], d=m["days"]), 32, role="usage")
            p.text(80, y + 138, rng.choice(EFFECTS), 23, fill=(90, 90, 100))
            y += 215
        footer(p, w, h, rng)
    elif layout == "front_only":
        w, h = 1000, 1400
        m = {"times": rng.choice([1, 2, 3, 4]), "days": rng.choice([1, 2, 3, 4, 5, 7, 10, 14, 30, 60, 90])}
        meds = []
        p = Page(w, h, bg, fonts, rng)
        y = header(p, w, rng) + 90
        a, b = rng.choice([("1일 {}회", "{}일분"), ("하루 {}번", "{}일분"), ("1일 {} 회", "{} 일분")])
        p.text(w // 2, y, a.format(m["times"]), 92, role="usage", bold=True, anchor="ma")
        p.text(w // 2, y + 140, b.format(m["days"]), 92, role="usage", bold=True, anchor="ma")
        p.text(w // 2, y + 300, rng.choice(["매 식후 30분에 복용", "식전 30분에 복용", "취침 전 복용"]), 46, anchor="ma")
        cautions(p, y + 420, rng)
        footer(p, w, h, rng)
        return p, [], m
    elif layout == "receipt":
        w, meds = 760, make_meds(split, rng.randint(2, 7), rng)
        h = 760 + 60 * len(meds)
        p = Page(w, h, (250, 250, 248), fonts, rng)
        p.text(w // 2, 30, "약제비 계산서 · 영수증", 36, bold=True, anchor="ma")
        p.text(40, 100, f"환자성명 {rng.choice(PEOPLE)}", 24)
        p.text(40, 140, f"조제일자 2026/{rng.randint(1, 12):02d}/{rng.randint(1, 28):02d}", 24)
        p.text(40, 180, "테스트용 가상 샘플 (실제 처방 아님)", 20)
        y = table(p, meds, rng, 30, 230, [("name", "약품명", 400), ("amount", "투약량", 100), ("times", "횟수", 100), ("days", "일수", 100)],
                  row_h=52, size=22, lined=rng.random() < 0.4)
        for label in ("약제비총액", "본인부담금", "보험자부담금"):
            y += 44
            p.text(40, y, label, 24)
            p.text(w - 40, y, f"{rng.randint(1, 60) * 100 + 1000:,}원", 24, role="price", anchor="ra")
        cautions(p, y + 70, rng, 2, x=40, size=19)
        p.text(40, h - 60, f"{rng.choice(PHARMACY)}  사업자번호 000-00-00000", 20)
    elif layout == "photo_table":  # 검증: 알약 사진 칸, 약 이름 아래 효능
        w, h, meds = 1300, 1550, make_meds(split, rng.randint(2, 5), rng)
        p = Page(w, h, bg, fonts, rng)
        y = header(p, w, rng) + 10
        y0 = y
        y = table(p, meds, rng, 170, y, [("name", "약품명 / 효능", 600), ("amount", "1회량", 150), ("times", "1일횟수", 150), ("days", "총일수", 150)],
                  row_h=96, size=28, shade=(222, 232, 250), lined=False, effect=True)
        for i in range(len(meds)):
            c = rng.choice([(250, 250, 250), (250, 220, 150), (250, 190, 190), (180, 210, 250)])
            p.d.ellipse([75, y0 + 74 + i * 96, 150, y0 + 124 + i * 96], fill=c, outline=(150, 150, 150))
        cautions(p, y + 50, rng)
        footer(p, w, h, rng)
    elif layout == "two_column":  # 평가: 2단 카드
        w, h, meds = 1400, 1300, make_meds(split, rng.randint(2, 6), rng)
        p = Page(w, h, bg, fonts, rng)
        y = header(p, w, rng) + 20
        for i, m in enumerate(meds):
            x, cy = 50 + (i % 2) * 660, y + (i // 2) * 245
            p.d.rectangle([x, cy, x + 630, cy + 225], outline=(120, 140, 170), width=2)
            p.d.rectangle([x, cy, x + 630, cy + 62], fill=(214, 226, 245))
            p.fit(x + 16, cy + 31, m["name"], 32, 598, role="name", bold=True, anchor="lm")
            p.text(x + 16, cy + 82, f"{amount_text(m, rng)}씩 {m['times']}회 {m['days']}일분", 36, role="usage", bold=True)
            p.text(x + 16, cy + 138, rng.choice(EFFECTS), 23, fill=(80, 80, 90))
            p.fit(x + 16, cy + 176, rng.choice(CAUTIONS), 20, 600, fill=(150, 60, 60))
        footer(p, w, h, rng)
    elif layout == "reordered_table":  # 평가: 열 순서가 다른 표
        w, h, meds = 1500, 1150, make_meds(split, rng.randint(2, 7), rng)
        p = Page(w, h, bg, fonts, rng)
        y = header(p, w, rng)
        y = table(p, meds, rng, 60, y + 10, [("name", "처방의약품의 명칭", 620), ("days", "총투약일수", 180), ("times", "1일투여횟수", 180),
                                             ("amount", "1회투약량", 180), ("effect", "약효", 220)], row_h=62, size=26, shade=(226, 240, 230))
        cautions(p, y + 30, rng, 2)
        footer(p, w, h, rng)
    elif layout == "package":  # 평가: 일반약 포장(일수 없음)
        w, h, meds = 1200, 760, make_meds(split, 1, rng)
        m = meds[0]
        m["days"] = None
        p = Page(w, h, rng.choice([(235, 245, 255), (255, 240, 225), (235, 250, 235)]), fonts, rng)
        p.d.rectangle([0, 0, w, 24], fill=rng.choice([(30, 90, 180), (200, 60, 60), (30, 130, 90)]))
        p.text(60, 60, "일반의약품", 28)
        p.fit(60, 120, m["name"], 88, w - 120, role="name", bold=True)
        p.text(60, 260, rng.choice(EFFECTS), 38)
        p.text(60, 350, "용법·용량", 30, bold=True)
        p.text(60, 400, f"성인 1회 {amount_text(m, rng)}, 1일 {m['times']}회 복용", 34, role="usage")
        cautions(p, 480, rng, 2)
        p.text(60, 660, "테스트용 가상 샘플 (실제 제품 아님)", 22)
    fields = [{k: m[k] for k in ("name", "official", "amount", "unit", "times", "days")} for m in meds]
    return p, fields, None


def degrade(page: np.ndarray, quads: np.ndarray, cond: str, r: np.random.Generator):
    """종이를 책상 위에 놓고 휴대전화로 찍은 것처럼 변형한다. 사각형 좌표도 같이 옮긴다."""
    h, w = page.shape[:2]
    has = lambda c: cond == c or (cond == "mixed" and r.random() < 0.55)  # noqa: E731
    if has("crumple"):
        gy, gx = np.mgrid[0:h, 0:w].astype(np.float32)
        a, f1, f2, ph = r.uniform(2, 4.5), r.uniform(1.5, 3.5), r.uniform(1.5, 3.5), r.uniform(0, 6)
        wave = np.sin(gx / w * 6.28 * f1 + gy / h * 6.28 * f2 + ph)
        page = cv2.remap(page, gx + a * wave, gy + a * wave, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        shade = 1 + 0.10 * np.cos(gx / w * 6.28 * f1 + gy / h * 6.28 * f2 + ph)
        for _ in range(int(r.integers(1, 4))):
            t, c = r.uniform(0, np.pi), r.uniform(0.2, 0.8)
            dist = (gx / w - c) * np.cos(t) + (gy / h - c) * np.sin(t)
            shade += 0.16 * np.sign(dist) * np.exp(-np.abs(dist) * 40)
        page = np.clip(page * shade[..., None], 0, 255).astype(np.uint8)
    m = int(0.10 * max(h, w))
    H, W = h + 2 * m, w + 2 * m
    base = r.uniform(55, 185) + r.uniform(-22, 22, 3).astype(np.float32)
    desk = np.full((H, W, 3), base, np.float32) + cv2.resize(r.normal(0, 9, (H // 24, W // 24, 1)).repeat(3, 2).astype(np.float32), (W, H))
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = src + m
    if has("perspective"):
        dst += r.uniform(-0.075, 0.075, (4, 2)).astype(np.float32) * [w, h]
    ang = r.uniform(-14, 14) if has("rotate") else r.uniform(-1.5, 1.5)
    R = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 0.94 if abs(ang) > 5 else 1.0)
    dst = cv2.transform(np.float32(dst)[None], R)[0]
    M = cv2.getPerspectiveTransform(src, np.float32(dst))
    img = cv2.warpPerspective(page, M, (W, H), flags=cv2.INTER_AREA).astype(np.float32)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, (W, H))[..., None] / 255.0
    img = img * mask + desk * (1 - mask)
    quads = cv2.perspectiveTransform(quads.reshape(-1, 1, 2).astype(np.float32), M).reshape(-1, 4, 2)
    gy, gx = np.mgrid[0:H, 0:W].astype(np.float32)
    if has("shadow"):
        t, c = r.uniform(0, 6.28), r.uniform(-0.2, 0.2)
        d = (gx / W - 0.5) * np.cos(t) + (gy / H - 0.5) * np.sin(t) - c
        img *= (1 - r.uniform(0.40, 0.68) / (1 + np.exp(-d * r.uniform(12, 60))))[..., None]
    if has("glare"):
        for _ in range(int(r.integers(1, 3))):
            cx, cy, sx, sy = r.uniform(.2, .8) * W, r.uniform(.2, .8) * H, r.uniform(.06, .16) * W, r.uniform(.04, .12) * H
            g = np.exp(-(((gx - cx) / sx) ** 2 + ((gy - cy) / sy) ** 2))
            img += (r.uniform(90, 175) * g)[..., None]
    img = np.clip(img * r.uniform(0.82, 1.06), 0, 255)
    side = r.uniform(1450, 1750)
    if has("lowres"):
        side = r.uniform(820, 1000)
    s = side / max(H, W)
    img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    quads = quads * s
    if has("blur"):
        if r.random() < 0.5:
            img = cv2.GaussianBlur(img, (0, 0), r.uniform(1.2, 2.0))
        else:
            k = int(r.integers(5, 9))
            ker = np.zeros((k, k), np.float32)
            ker[k // 2] = 1 / k
            ker = cv2.warpAffine(ker, cv2.getRotationMatrix2D((k / 2 - .5, k / 2 - .5), r.uniform(0, 180), 1), (k, k))
            img = cv2.filter2D(img, -1, ker / max(ker.sum(), 1e-6))
    img = np.clip(img + r.normal(0, r.uniform(1.5, 5), img.shape), 0, 255).astype(np.uint8)
    return img, quads, int(r.integers(55, 92))


def make_one(job):
    split, idx, layout, conds, out = job
    seed = {"train": 1, "val": 2, "test": 3}[split] * 1_000_000 + idx
    p, meds, common = render(layout, split, random.Random(seed))
    page = cv2.cvtColor(np.array(p.im), cv2.COLOR_RGB2BGR)
    quads = np.float32([l["quad"] for l in p.lines])
    rows = []
    for c in conds:
        r = np.random.default_rng([seed, CONDITIONS.index(c)])
        img, q, jq = degrade(page, quads, c, r)
        name = f"{split}_{idx:05d}_{layout}_{c}.jpg"
        cv2.imwrite(str(Path(out) / "images" / name), img, [cv2.IMWRITE_JPEG_QUALITY, jq])
        rows.append({"image": name, "doc": f"{split}_{idx:05d}", "split": split, "layout": layout, "condition": c, "source": "synthetic",
                     "lines": [{"text": l["text"], "role": l["role"], "quad": np.round(qq, 1).tolist()} for l, qq in zip(p.lines, q)],
                     "medications": meds, "common": common})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["train", "val", "test"], required=True)
    ap.add_argument("--docs", type=int, required=True)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--all-conditions", action="store_true", help="문서마다 모든 촬영 조건을 만든다(평가용)")
    ap.add_argument("--layouts", default="", help="쉼표로 여러 개. 비우면 그 split의 배치")
    ap.add_argument("--name", default="", help="data/synthetic 아래 폴더 이름. 비우면 split과 같음")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    out = ROOT / "data" / "synthetic" / (a.name or a.split)
    layouts = a.layouts.split(",") if a.layouts else LAYOUTS[a.split]
    (out / "images").mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.start + 77)
    jobs = []
    for i in range(a.start, a.start + a.docs):
        layout = layouts[i % len(layouts)]
        conds = CONDITIONS if a.all_conditions else [rng.choice(CONDITIONS + ["mixed"] * 4)]
        jobs.append((a.split, i, layout, conds, str(out)))
    n = 0
    with ProcessPoolExecutor(a.workers) as ex, open(out / "labels.jsonl", "a" if a.start and not a.name else "w", encoding="utf-8") as f:
        for rows in ex.map(make_one, jobs, chunksize=4):
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                n += 1
    print(f"{a.split}: 문서 {a.docs}개, 이미지 {n}장 → {out}")


if __name__ == "__main__":
    main()
