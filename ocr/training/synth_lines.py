"""한 줄짜리 어려운 예제를 만든다: 다양한 약 이름, 함량, 1회량, 용법을 작고 흐리고 거친 글자로 그린다.

1회차 학습의 두 문제를 겨냥한다. 약 이름과 글꼴은 학습용 묶음만 쓴다.
- 160mg을 1600mg으로 읽는 등 숫자에 0을 덧붙임 → 실제로 없는 함량까지 숫자를 무작위로 섞어, 외운 함량이 아니라 보이는 숫자를 읽게 한다.
- 자주 나오지 않는 글자를 잊음(효능→호능) → 현대 한글 2,350자에서 고른 뜻 없는 글자열을 섞는다.
"""
import argparse
import json
import random
import re
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .synth import FONTS, ROOT, covers, drug_names, font, shorten_units

AMOUNT = ["0.25", "0.5", "0.75", "1", "1.0", "1.00", "1.25", "1.5", "2", "2.0", "2.5", "3", "4", "5", "7.5", "10", "12.5", "15", "20"]
UNIT = ["정", "캡슐", "캡슐", "캡슐", "포", "mL", "방울", "g", "회"]
SLOT = ["아침", "점심", "저녁", "취침 전", "식후 30분", "식전 30분", "식후", "자기 전"]
WORDS = "내복약 조제약 복용 투약 처방 일수 횟수 용량 약품명 총일수 하루 매일 필요시 충분한 물과 함께 삼켜서 냉장 보관 약국 병원 전화 상담 주의 졸음 운전 음주 증상 열 통증 혈압 혈당 위장 기침 가래 알레르기 어린이 손이 닿지 않는 곳에 두세요 드세요 하세요 약사 의사 문의".split()


PLACE = "서울특별시 부산광역시 대구광역시 인천광역시 광주광역시 대전광역시 경기도 강원도 충청북도 전라남도 경상북도 제주시 수원시 성남시 중구 북구 남구 강남구 서초구 종로구 달서구 분당구 중앙로 시청로 역전길 대학로 산업단지로 테헤란로 한강대로 번길".split()
GOODS = "우유 두부 계란 콩나물 식빵 생수 커피 녹차 라면 김밥 떡볶이 비빔밥 냉면 만두 치즈 버터 딸기 사과 바나나 포도 감자 양파 마늘 고추 새우 오징어 참치 연어 소고기 돼지고기 닭가슴살 샌드위치 샐러드 케이크 쿠키 초콜릿 사탕 젤리 아이스크림 주스 콜라 사이다 맥주 소주 휴지 물티슈 비누 샴푸 치약 칫솔 수건 양말 장갑 우산 볼펜 노트 메모지 스티커 인형 키링 가방 지갑 컵 접시 냄비 건전지 충전기 케이블 이어폰 마스크 밴드 세제 섬유유연제 라벨 봉투".split()
SHOP = "합계 소계 총액 부가세 과세물품 면세물품 할인 할인액 받을금액 받은금액 거스름돈 현금 카드 신용카드 승인번호 승인일시 가맹점 매장명 상호 대표자 사업자번호 전화번호 주소 품명 단가 수량 금액 주문번호 결제금액 일시불 할부개월 포인트 적립 영수증 교환 환불 반품 고객센터 배달비 포장 봉투 감사합니다 재질 규격 원산지 제조국 제조원 수입원 판매원 제조년월 유통기한 소비기한 사용연령 주의사항 내용량 원재료명 영양정보 나트륨 탄수화물 당류 지방 단백질 보관방법 구입처 안전기준 표시사항 모델명 색상 사이즈 크기 중량".split()
ENGLISH = "MADE IN KOREA CHINA the and with for of to your care water oil acid extract skin hand cream soap paper cotton coffee latte americano size large small total card cash tax free sale new best original natural vitamin plus green black white blue store open daily keep away from children warning caution net weight product model serial date time order table menu cup hot ice set box pack www com kr net SNS WIFI POS TEL FAX".split()
ENDING = "하십시오 마십시오 해주세요 하세요 있습니다 없습니다 됩니다 바랍니다 가능합니다 드립니다 합니다".split()


def everyday(rng: random.Random, syll: list[str]) -> str:
    """영수증, 제품 라벨, 안내문처럼 약봉투가 아닌 글자. 공개 모델이 원래 잘 읽던 글자를 잊지 않게 한다."""
    d = lambda n: "".join(str(rng.randint(0, 9)) for _ in range(n))  # noqa: E731
    won = lambda: f"{rng.randint(1, 990) * rng.choice([10, 50, 100, 100, 1000]):,}"  # noqa: E731
    pick = lambda w, a, b: rng.sample(w, rng.randint(a, b))  # noqa: E731
    k = rng.randint(0, 13)
    if k == 0:
        return rng.choice([won(), won() + "원", won() + " 원", "-" + won(), f"{won()} {rng.randint(1, 9)} {won()}", f"₩{won()}"])
    if k == 1:
        return f"{rng.choice(SHOP)}{rng.choice([':', ' :', ': ', ' '])}{rng.choice([won() + '원', d(8), rng.choice(GOODS), won()])}"
    if k == 2:
        return rng.choice(["[{}] {}", "[{}]{}", "({}) {}", "■ {} {}", "※ {} {}", "* {} {}", "- {} {}"]).format(rng.choice(SHOP), rng.choice(SHOP + GOODS))
    if k == 3:
        return " ".join([*pick(PLACE, 2, 3), str(rng.randint(1, 400))]) + rng.choice(["", f", {rng.randint(1, 20)}층", f" {rng.randint(101, 1500)}호", f"번길 {rng.randint(1, 99)}"])
    if k == 4:
        return rng.choice(["TEL ", "전화 ", "Tel. ", "고객센터 ", "FAX:", ""]) + rng.choice([f"0{rng.randint(2, 64)}-{d(3)}-0000", f"1{d(3)}-0000", f"0{rng.randint(31, 64)}){d(3)}-0000", f"0{rng.randint(31, 64)}.{d(3)}.0000"])
    if k == 5:
        y, m, dd = rng.randint(2019, 2029), rng.randint(1, 12), rng.randint(1, 28)
        return rng.choice([f"{y}-{m:02d}-{dd:02d}", f"{y}.{m:02d}.{dd:02d}", f"{y}/{m:02d}/{dd:02d}", f"{y}년 {m}월 {dd}일", f"{y % 100}-{m:02d}-{dd:02d}"]) + rng.choice(["", f" {rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}", f" {rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}", " 까지"])
    if k == 6:
        t = " ".join(pick(ENGLISH, 1, 4))
        return rng.choice([t, t.upper(), t.title(), t.lower()])
    if k == 7:
        w = [x.lower() for x in pick(ENGLISH, 1, 2)]
        return rng.choice([f"www.{''.join(w)}.co.kr", f"@{'_'.join(w)}", f"#{rng.choice(GOODS)}", f"{w[0]}.com"])
    if k == 8:
        return rng.choice([f"{d(13)}", f"{rng.choice('ABCDEFGHKLMNPRSTX')}{d(rng.randint(3, 7))}", f"{d(4)}-{d(4)}", f"NO.{d(5)}", f"{d(2)}x{d(2)}cm", f"{rng.randint(1, 300)}x{rng.randint(1, 300)}mm", f"{rng.randint(1, 99)}.{d(1)}%", f"{rng.randint(1, 900)}{rng.choice(['g', 'kg', 'ml', 'mL', 'L', 'kcal', '매', '개입', 'cm'])}"])
    if k == 9:
        return f"{rng.choice(['', '0' + d(1) + ' ', '0' + d(1) + '. ', '+ '])}{' '.join(pick(GOODS, 1, 3))}{rng.choice(['', f' {rng.randint(2, 900)}g', f' {rng.randint(1, 9)}개', f'({rng.choice(GOODS)})', f' {rng.randint(1, 30)}입'])}"
    if k == 10:
        return ", ".join(pick(GOODS, 2, 4)) + rng.choice(["", "(국내산)", " 함유", " 등"])
    if k in (11, 12):
        return f"{rng.choice(['', '① ', '② ', '③ ', '1. ', '2. ', '• '])}{rng.choice(SHOP + GOODS)}{rng.choice(['은', '는', '을', '를', '에', '의', '과', ' 및'])} {' '.join(pick(WORDS + SHOP, 1, 3))} {rng.choice(ENDING)}" + rng.choice(["", ".", "."])
    return "".join(rng.choice(syll) for _ in range(rng.randint(2, 5))) + rng.choice([" ", "(", "·", "/", ""]) + "".join(rng.choice(syll) for _ in range(rng.randint(2, 6)))


def sample(rng: random.Random, names: list[str], syll: list[str]) -> tuple[str, str]:
    k = rng.random()
    if k < .22:
        return shorten_units(rng.choice(names), rng), "name"
    if k < .42:  # 이름은 그대로 두고 함량만 무작위로
        stem = re.split(r"[\d(]", rng.choice(names))[0][:12]
        n = lambda: rng.choice([str(rng.randint(1, 9)), str(rng.randint(10, 99)), str(rng.randint(1, 99) * 10), str(rng.randint(1, 30) * 50), str(rng.randint(100, 2000)), f"{rng.randint(0, 20)}.{rng.randint(1, 9)}", f"{rng.randint(0, 9)}.{rng.randint(1, 99):02d}"])  # noqa: E731
        return stem + rng.choice([n(), n(), f"{n()}/{n()}", f"{n()}/{n()}/{n()}"]) + rng.choice(["mg", "mg", "mg", "밀리그램", "g", "%", "mL", "㎍", ""]), "strength"
    if k < .54:
        return rng.choice(AMOUNT) + rng.choice(["", " "]) + rng.choice(UNIT), "amount"
    if k < .70:
        t, d, a, u = rng.randint(1, 4), rng.choice([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 14, 15, 20, 21, 28, 30, 60, 90]), rng.choice(AMOUNT), rng.choice(UNIT)
        return rng.choice([f"1일 {t}회 {d}일분", f"하루 {t}번 {d}일분", f"1회 {a}{u}씩 1일 {t}회", f"1일 {t}회, 1회 {a}{u}", f"{t}회", f"{d}일", f"{d}일분", f"매 식후 30분 1일 {t}회", f"1일{t}회 {d}일", f"{rng.choice(SLOT)} {a}{u}",
                           f"{', '.join(rng.sample(SLOT[:4], 2))} {rng.choice(SLOT[4:])}", f"총 {t * d}{u}", f"{a} {t} {d}"]), "usage"
    if k < .78:
        return " ".join(rng.sample(WORDS, rng.randint(2, 6))) + rng.choice(["", ".", ","]), "etc"
    return "".join(rng.choice(syll) for _ in range(rng.randint(2, 9))) + rng.choice(["", str(rng.randint(1, 999)), rng.choice(["mg", "%", "g", "mL"])]), "random"


def degrade(im: np.ndarray, r: np.random.Generator, blur: float = .055) -> np.ndarray:
    h, w = im.shape[:2]
    q = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    j = r.uniform(-.06, .06, (4, 2)).astype(np.float32) * h
    im = cv2.warpPerspective(im, cv2.getPerspectiveTransform(q, q + j), (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    if r.random() < .5:
        t = np.linspace(0, 1, w, dtype=np.float32)[None, :, None]
        im *= r.uniform(.45, 1.05) * (1 - t) + r.uniform(.45, 1.05) * t
    k = r.random()
    if k < .35:
        im = cv2.GaussianBlur(im, (0, 0), h * r.uniform(.015, blur))
    elif k < .5:
        n = max(3, int(h * r.uniform(.08, .2)))
        ker = np.zeros((n, n), np.float32)
        ker[n // 2] = 1
        ker = cv2.warpAffine(ker, cv2.getRotationMatrix2D((n / 2 - .5,) * 2, r.uniform(0, 180), 1), (n, n))
        im = cv2.filter2D(im, -1, ker / max(ker.sum(), 1e-6))
    im = np.clip(im + r.normal(0, r.uniform(1, 9), im.shape), 0, 255).astype(np.uint8)
    im = cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, int(r.integers(40, 92))])[1], 1)
    return im


def _ksx(c: str) -> bool:
    try:
        return len(c.encode("euc_kr")) == 2
    except UnicodeEncodeError:
        return False


def job(a):
    seed, n, daily, blur, folders = a
    rng, r = random.Random(seed), np.random.default_rng(seed)
    cv2.setNumThreads(1)
    names = drug_names("train")
    syll = [c for c in map(chr, range(0xAC00, 0xD7A4)) if _ksx(c)]
    faces = [str(f) for d in folders for f in sorted((FONTS / d).glob("*.ttf"))]
    out = []
    while len(out) < n:
        text, role = (everyday(rng, syll), "everyday") if daily and rng.random() < daily else sample(rng, names, syll)
        face = rng.choice(faces)
        if not covers(face, text) or len(text) > 34:
            continue
        size = rng.choice([14, 16, 18, 20, 22, 24, 28, 34, 42])
        f = font(face, size, rng.random() < .3)
        x0, y0, x1, y1 = f.getbbox(text)
        pad = [size * rng.uniform(.02, .35) for _ in range(4)]
        bg = tuple(rng.randint(205, 255) for _ in range(3)) if rng.random() < .85 else tuple(rng.randint(150, 225) for _ in range(3))
        ink = tuple(rng.randint(0, 95) for _ in range(3))
        if rng.random() < .04:
            bg, ink = (rng.randint(20, 90), rng.randint(40, 110), rng.randint(90, 170)), (250, 250, 250)
        im = Image.new("RGB", (int(x1 - x0 + pad[0] + pad[1]) + 2, int(y1 - y0 + pad[2] + pad[3]) + 2), bg)
        d = ImageDraw.Draw(im)
        if rng.random() < .12:  # 표의 선이 글자 옆에 걸친 경우
            y = rng.choice([0, im.height - 1])
            d.line([0, y, im.width, y], fill=(120, 125, 140), width=1)
        d.text((pad[0] - x0, pad[2] - y0), text, font=f, fill=ink)
        a_ = degrade(cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR), r, blur)
        w = max(16, round(a_.shape[1] * 48 / a_.shape[0]))
        out.append((cv2.imencode(".jpg", cv2.resize(a_, (w, 48), interpolation=cv2.INTER_LINEAR), [cv2.IMWRITE_JPEG_QUALITY, 96])[1].tobytes(), w, text, role, "line"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30000)
    ap.add_argument("--out", default="lines_r2")
    ap.add_argument("--everyday", type=float, default=0, help="약봉투가 아닌 일상 글자의 비율")
    ap.add_argument("--blur", type=float, default=.055, help="가장 센 흐림(글자 높이에 대한 비율)")
    ap.add_argument("--fonts", default="train")
    ap.add_argument("--seed", type=int, default=9_000_000)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    out, idx, pos = ROOT / "data/crops" / a.out, [], 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out.with_suffix(".bin"), "wb") as f, ProcessPoolExecutor(a.workers) as ex:
        for part in ex.map(job, [(a.seed + i, 500, a.everyday, a.blur, a.fonts.split(",")) for i in range(a.n // 500)]):
            for buf, w, t, role, c in part:
                f.write(buf)
                idx.append([pos, len(buf), w, t, role, c])
                pos += len(buf)
    out.with_suffix(".idx.json").write_text(json.dumps(idx, ensure_ascii=False), "utf-8")
    print(a.out, len(idx), "줄", round(pos / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
