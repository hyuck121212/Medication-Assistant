"""정보 추출 규칙 시험. 모델 없이 글자와 위치만 넣어 확인한다."""
import json
from pathlib import Path

import numpy as np
import pytest

from ocr.drugs import DrugIndex, normalize, numbers
from ocr.engine import Line, order_quad
from ocr.evaluate import score_lines
from ocr.parse import Parser

ROOT = Path(__file__).resolve().parents[1]
INDEX = DrugIndex()
needs_db = pytest.mark.skipif(not INDEX.rows, reason="data/drugs.sqlite3 없음 (scripts/build_drug_db.py)")


@pytest.fixture(scope="module")
def parse():
    return Parser(INDEX)


def ln(text, x, y, w=None, conf=0.99, hh=30):
    w = w or 18 * len(text)
    return Line(text, conf, np.float32([[x, y], [x + w, y], [x + w, y + hh], [x, y + hh]]), conf, [conf] * len(text))


def table(rows, heads=("약품명", "1회량", "1일횟수", "총일수")):
    xs = (60, 520, 700, 880)
    out = [ln(h, x, 100) for h, x in zip(heads, xs)]
    for i, r in enumerate(rows):
        out += [ln(*((t, x, 180 + 70 * i) if isinstance(t, str) else (t[0], x, 180 + 70 * i, None, t[1]))) for t, x in zip(r, xs) if t]
    return out


NAMES = ["타이레놀정500밀리그람", "무코스타정"]


@needs_db
def test_table(parse):
    r = parse(table([(NAMES[0], "1정", "3회", "5일"), (NAMES[1], "0.5정", "2회", "7일")]))["medications"]
    assert [(m["times"]["value"], m["days"]["value"], m["amount"]["value"], m["unit"]) for m in r] == [(3, 5, 1, "정"), (2, 7, 0.5, "정")]
    assert all(m[k]["box"] for m in r for k in ("name", "times", "days", "amount"))


@needs_db
def test_column_order_follows_headers(parse):
    r = parse(table([(NAMES[0], "3", "5", "1")], ("약품명", "횟수", "일수", "1회량")))["medications"][0]
    assert (r["times"]["value"], r["days"]["value"], r["amount"]["value"]) == (3, 5, 1)


@needs_db
def test_missing_cell_is_not_filled(parse):
    m = parse(table([(NAMES[0], "1정", "3회", "5일"), (NAMES[1], "1정", None, "5일")]))["medications"][1]
    assert m["times"]["value"] is None and m["times"]["status"] == "missing"


@needs_db
def test_unclear_number_needs_check(parse):
    m = parse(table([(NAMES[0], "1정", ("3회", 0.55), "5일"), (NAMES[1], "1정", "2회", "5일")]))["medications"][0]
    assert m["times"]["status"] == "check"


@needs_db
@pytest.mark.parametrize("bad", ["l회", "O회", "S회", "?회", "-회"])
def test_letters_are_not_turned_into_digits(parse, bad):
    m = parse(table([(NAMES[0], "1정", bad, "5일"), (NAMES[1], "1정", "2회", "5일")]))["medications"][0]
    assert m["times"]["value"] is None


@needs_db
@pytest.mark.parametrize("bad", ["99회", "0회"])
def test_impossible_number_is_not_confirmed(parse, bad):
    m = parse(table([(NAMES[0], "1정", bad, "5일"), (NAMES[1], "1정", "2회", "5일")]))["medications"][0]
    assert m["times"]["status"] != "ok"


@needs_db
def test_similar_name_is_only_a_candidate(parse):
    m = parse(table([("타이레눌정5OOmg", "1정", "3회", "5일"), (NAMES[1], "1정", "2회", "5일")]))["medications"][0]
    assert m["name"]["value"] == "타이레눌정5OOmg" and m["name"]["status"] == "check" and m["name"]["candidates"]


@needs_db
def test_other_strength_is_flagged(parse):
    m = parse(table([("타이레놀정5000밀리그람", "1정", "3회", "5일"), (NAMES[1], "1정", "2회", "5일")]))["medications"][0]
    assert m["name"]["status"] == "check"


@needs_db
def test_front_only_and_conflict(parse):
    r = parse([ln("내복약", 100, 50), ln("1일 3회 5일분", 100, 200)])
    assert r["medications"] == [] and r["common"]["times"]["value"] == 3 and r["common"]["days"]["value"] == 5
    r = parse([ln("1일 3회 5일분", 100, 200), ln("1일 2회 7일분", 100, 300)])
    assert r["common"]["times"]["value"] is None and r["common"]["days"]["value"] is None


@needs_db
def test_nothing_from_unrelated_text(parse):
    for lines in ([], [ln("영수증", 10, 10), ln("합계 12,000원", 10, 80), ln("2026-03-10", 10, 150)]):
        r = parse(lines)
        assert r["medications"] == [] and r["common"]["times"]["value"] is None and r["warnings"]


@needs_db
@pytest.mark.parametrize("text", ["혈당을 낮추는 약", "해열, 진통, 소염제", "0.5캡슐", "1법순"])
def test_effects_and_amounts_are_not_medicine_names(parse, text):
    r = parse([ln(NAMES[0], 60, 100), ln("1일 3회 5일분", 60, 150), ln(text, 60, 300), ln("1일 2회", 60, 350)])["medications"]
    assert [m["name"]["value"] for m in r] == [NAMES[0]]


def test_normalize_and_numbers():
    assert normalize("타이레놀정 500밀리그램(아세트아미노펜)") == normalize("타이레놀정500mg")
    assert numbers("투스타핀정5/20mg") != numbers("투스타핀정10/20mg")


def test_order_quad_and_scoring():
    q = np.float32([[10, 0], [0, 0], [0, 5], [10, 5]])
    assert order_quad(q).tolist() == [[0, 0], [10, 0], [10, 5], [0, 5]]
    gt = [{"text": "1일 3회", "quad": [[0, 0], [100, 0], [100, 20], [0, 20]]}]
    s = score_lines(gt, [Line("1일 8회", 1, np.float32([[2, 2], [98, 2], [98, 18], [2, 18]]))])
    assert (s["err"], s["chars"], s["ok"]) == (1, 4, 0)


@pytest.mark.skipif(not (ROOT / "data/synthetic/val/labels.jsonl").exists(), reason="합성 자료 없음")
def test_splits_do_not_overlap():
    from ocr.training.synth import drug_names
    a, b, c = (set(drug_names(s)) for s in ("train", "val", "test"))
    assert a and b and c and not (a & b or a & c or b & c)
    lay = {}
    for s in ("train", "val", "test"):
        rows = [json.loads(x) for x in open(ROOT / f"data/synthetic/{s}/labels.jsonl", encoding="utf-8")]
        lay[s] = {r["layout"] for r in rows}
        assert {m["official"] for r in rows for m in r["medications"]} <= {"train": a, "val": b, "test": c}[s]
    assert not (lay["train"] & lay["val"] or lay["train"] & lay["test"] or lay["val"] & lay["test"])


@needs_db
def test_real_engine_reads_sample_and_rejects_blank():
    import cv2
    from ocr.engine import OcrEngine
    eng = OcrEngine()
    assert eng(np.full((600, 600, 3), 240, np.uint8)) == []
    r = Parser(INDEX)(eng(cv2.imread(str(ROOT / "samples/bag_table.jpg"))))["medications"]
    assert len(r) == 4 and [m["times"]["value"] for m in r] == [2, 2, 2, 4] and [m["days"]["value"] for m in r] == [90, 90, 90, 30]


@needs_db
def test_blurry_photo_is_reported():
    import cv2
    from backend.ocr_service import OcrService
    img, svc = cv2.imread(str(ROOT / "samples/bag_table.jpg")), OcrService()
    jpg = lambda im: cv2.imencode(".jpg", im)[1].tobytes()  # noqa: E731
    assert svc.read(jpg(img))["blurry"] is False
    assert svc.read(jpg(cv2.GaussianBlur(img, (0, 0), 6)))["blurry"] is True


@needs_db
@pytest.mark.parametrize("heads", [("약품명", "두약량", "회수", "충일수"), ("약출명/효능", "1회명", "1일환수", "총일수")])
def test_blurred_headers_keep_their_columns(parse, heads):
    m = parse(table([(NAMES[0], "1", "3", "5"), (NAMES[1], "0.5", "2", "7")], heads))["medications"]
    assert [(x["amount"]["value"], x["times"]["value"], x["days"]["value"]) for x in m] == [(1, 3, 5), (0.5, 2, 7)]


@needs_db
def test_unreadable_header_uses_only_units_in_the_cell(parse):
    r = parse(table([(NAMES[0], "1정", "3회", "5일"), (NAMES[1], "2정", "2회", "7일")], ("약품명", "%6", "횟수", "일수")))["medications"]
    assert [x["amount"]["value"] for x in r] == [1, 2]
    r = parse(table([(NAMES[0], "1", "3", "5"), (NAMES[1], "2", "2", "7")], ("약품명", "%6", "횟수", "일수")))["medications"]
    assert all(x["amount"]["value"] is None for x in r)  # 단위도 제목도 없으면 비워 둔다


@needs_db
def test_blurred_unit_and_lost_decimal_point(parse):
    m = parse(table([(NAMES[0], "1캠슐", "3회", "5일"), (NAMES[1], "05정", "2회", "7일")]))["medications"]
    assert (m[0]["amount"]["value"], m[0]["amount"]["status"]) == (1, "check")
    assert m[1]["amount"]["value"] is None


@needs_db
def test_receipt_prices_are_not_medicines(parse):
    lines = table([(NAMES[0], "1", "3", "5"), (NAMES[1], "1", "2", "5")]) + [ln("약제비총액", 60, 330), ln("5,200원", 860, 330)]
    assert len(parse(lines)["medications"]) == 2


def test_blurry_photo_asks_about_everything():
    from ocr.parse import ask_all, field
    p = {"medications": [{"name": field("가", ok=True), "days": field(None), "unit": "정"}], "common": {"times": field(3, ok=True)}, "warnings": []}
    ask_all(p, "사진이 흐려요")
    assert (p["medications"][0]["name"]["status"], p["medications"][0]["days"]["status"], p["common"]["times"]["status"]) == ("check", "missing", "check")


@needs_db
def test_candidates_prefer_similar_shapes():
    assert INDEX.search("타이레눌정500밀리그람", 1)[0]["name"].startswith("타이레놀정500")


@needs_db
def test_typo_inside_parentheses_is_flagged(parse):
    rows = [("이바넬주(이반드론산나트름일수화물)", "1정", "3회", "5일"), ("이바넬주(이반드론산나트륨일수화물)", "1정", "3회", "5일")]
    assert [m["name"]["status"] for m in parse(table(rows))["medications"]] == ["check", "ok"]
