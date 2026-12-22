"""README에 넣을 화면 모음(docs/images/screens-*.png)을 만든다. 원본은 tests/e2e.py --shots 로 찍은 실제 화면이다."""
from pathlib import Path

from PIL import Image

D = Path(__file__).resolve().parents[1] / "docs/images"
SETS = {"screens-register": ["02-home", "04-crop", "05-check", "07-start"], "screens-daily": ["08-today", "10-history", "11-month", "12-chat"],
        "screens-access": ["13-large-text", "14-high-contrast", "17-write", "01-login"]}
for name, items in SETS.items():
    ims = [Image.open(D / f"{n}.png").convert("RGB").resize((390, 844), Image.LANCZOS) for n in items]
    sheet = Image.new("RGB", (390 * len(ims) + 24 * (len(ims) + 1), 844 + 48), (228, 231, 240))
    for i, im in enumerate(ims):
        sheet.paste(im, (24 + i * 414, 24))
    sheet.save(D / f"{name}.png", optimize=True)
    print(name, sheet.size)
