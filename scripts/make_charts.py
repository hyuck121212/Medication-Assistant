"""reports/runs 의 측정 결과로 README에 넣을 그림을 그린다. 숫자는 모두 JSON에서 읽는다."""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUNS, OUT = ROOT / "reports/runs", ROOT / "docs/images"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE = "#257de0", "#f47230"
for f in ("NanumGothic-Regular.ttf", "NanumGothic-Bold.ttf"):
    font_manager.fontManager.addfont(str(ROOT / "data/fonts/train" / f))
plt.rcParams.update({"font.family": "NanumGothic", "font.size": 10.5, "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK,
                     "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False, "axes.axisbelow": True,
                     "figure.facecolor": "white", "savefig.facecolor": "white", "axes.unicode_minus": False})


def run(name, group="all"):
    return json.loads((RUNS / f"{name}.json").read_text("utf-8"))["results"][group]


def hbars(ax, labels, series, title, fmt="{:.1f}", hi=None):
    """series: [(이름, 값 목록, 색)]"""
    n, h = len(series), 0.62 / len(series)
    top = hi or max(max(v) for _, v, _ in series) * 1.18
    for k, (name, vals, color) in enumerate(series):
        ys = [i + (k - (n - 1) / 2) * (h + 0.04) for i in range(len(labels))]
        ax.barh(ys, vals, h, color=color, label=name)
        for y, v in zip(ys, vals):
            ax.text(v + top * 0.012, y, fmt.format(v), va="center", fontsize=9.5, color=INK)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_ylim(len(labels) - 0.5, -0.5)
    ax.set_xlim(0, top)
    ax.tick_params(length=0)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_title(title, loc="left", fontsize=11, color=INK, pad=8)


def save(fig, name):
    fig.savefig(OUT / name, dpi=160, bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)
    print(name)


def engines():
    rows = [("eng_paddle", "PP-OCRv6 검출 + PP-OCRv5 인식"), ("eng_trocr", "PP-OCRv6 검출 + TrOCR"), ("eng_tesseract_lines", "PP-OCRv6 검출 + Tesseract"),
            ("eng_tesseract", "Tesseract"), ("eng_easyocr", "EasyOCR")]
    r = [run(k) for k, _ in rows]
    fig, ax = plt.subplots(1, 3, figsize=(11.5, 3.1), sharey=True)
    for a, key, title, fmt in zip(ax, ("med_all_ok", "cer", "p50_s"), ("약 정보가 모두 맞은 비율 (%, 높을수록 좋음)", "글자 오류율 (%, 낮을수록 좋음)", "한 장 처리 시간 (초, 중앙값)"), ("{:.1f}", "{:.1f}", "{:.1f}")):
        hbars(a, [n for _, n in rows], [("", [x[key] for x in r], BLUE)], title, fmt)
    fig.tight_layout(w_pad=2)
    save(fig, "chart-engines.png")


def rounds():
    d = json.loads((RUNS / "rounds.json").read_text("utf-8"))
    fig, ax = plt.subplots(1, 2, figsize=(10.5, 0.62 * len(d) + 1.2), sharey=True)
    for a, key, title in zip(ax, ("val", "real_dev"), ("가상 약봉투 검증 줄: 글자 오류율 (%)", "실제 사진 개발용 줄: 글자 오류율 (%)")):
        hbars(a, [x["label"] for x in d], [("", [x[key] for x in d], BLUE)], title, "{:.2f}")
    fig.tight_layout(w_pad=2)
    save(fig, "chart-rounds.png")


def conditions():
    names = {"clean": "깨끗함", "rotate": "기울어짐", "perspective": "비스듬함", "shadow": "그림자", "glare": "빛 반사", "crumple": "구김", "blur": "흐림", "lowres": "낮은 해상도", "mixed": "여러 조건 겹침"}
    keys = [k for k in names if f"cond:{k}" in json.loads((RUNS / "final_test_base.json").read_text("utf-8"))["results"]]
    fig, ax = plt.subplots(figsize=(8.2, 0.56 * len(keys) + 1.3))
    hbars(ax, [names[k] for k in keys], [("공개 모델", [run("final_test_base", f"cond:{k}")["med_all_ok"] for k in keys], ORANGE),
                                         ("최종 (추가 학습 + 조명 보정)", [run("final_test_tuned", f"cond:{k}")["med_all_ok"] for k in keys], BLUE)],
          "가상 약봉투 시험: 약 정보가 모두 맞은 비율 (%)", hi=112)
    ax.legend(loc="upper center", bbox_to_anchor=(0.45, -0.07), ncol=2, frameon=False)
    save(fig, "chart-conditions.png")


if __name__ == "__main__":
    for f in sys.argv[1:] or ("engines", "rounds", "conditions"):
        globals()[f]()
