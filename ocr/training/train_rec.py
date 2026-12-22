"""korean_PP-OCRv5_mobile_rec을 약봉투 글자에 맞게 추가 학습한다(CPU, CTC).

- 시작 가중치: PaddlePaddle/korean_PP-OCRv5_mobile_rec_safetensors (Apache-2.0)
- 배치 정규화 통계는 고정한다. 작은 배치와 합성 자료에 통계가 끌려가는 것을 막기 위해서다.
- 일정 간격으로 체크포인트를 저장하고 --resume 으로 이어서 학습한다.

예) python -m ocr.training.train_rec --train train_r1 --val val --out r1 --steps 2500
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from ..engine import MODELS, load_charset
from ..evaluate import clean, edit_distance

ROOT = Path(__file__).resolve().parents[2]
BASE = MODELS / "pretrained" / "korean_PP-OCRv5_mobile_rec_safetensors"
CHARS = load_charset(MODELS / "pretrained" / "korean_PP-OCRv5_mobile_rec_onnx" / "inference.yml")
LUT = {c: i for i, c in reversed(list(enumerate(CHARS))) if c}


def conv_bn(conv: nn.Conv2d, bn: nn.BatchNorm2d):
    """합성곱과 배치 정규화를 합성곱 하나로 합친 가중치와 편향."""
    t = bn.weight / torch.sqrt(bn.running_var + bn.eps)
    return conv.weight * t.view(-1, 1, 1, 1), bn.bias - bn.running_mean * t


class FusedRep(nn.Module):
    """여러 갈래로 나뉜 학습용 층(RepLayer)을 같은 계산을 하는 합성곱 하나로 합친 것.

    배치 정규화 통계를 고정하고 학습하므로 갈래를 유지할 이유가 없고, CPU에서 몇 배 빨라진다.
    """

    def __init__(self, r):
        super().__init__()
        k = r.kernel_size
        self.conv = nn.Conv2d(r.in_channels, r.out_channels, k, r.stride, r.padding, groups=r.groups)
        self.lab, self.act, self.stride = r.lab, r.act, r.stride
        W, B = torch.zeros_like(self.conv.weight), torch.zeros_like(self.conv.bias)
        for m in [*r.conv_symmetric, *([r.conv_small_symmetric] if r.conv_small_symmetric is not None else [])]:
            w, b = conv_bn(m.convolution, m.normalization)
            pad = (k - w.shape[-1]) // 2
            W, B = W + F.pad(w, [pad] * 4), B + b
        if r.identity is not None:
            bn = r.identity
            t = bn.weight / torch.sqrt(bn.running_var + bn.eps)
            eye = torch.zeros_like(W)
            i = torch.arange(r.out_channels)
            eye[i, i % (r.in_channels // r.groups), k // 2, k // 2] = t
            W, B = W + eye, B + bn.bias - bn.running_mean * t
        self.conv.weight.data, self.conv.bias.data = W.detach().clone(), B.detach().clone()

    def forward(self, x):
        x = self.lab(self.conv(x))
        return x if self.stride == 2 else self.act(x)


def fuse(m: nn.Module) -> nn.Module:
    for name, c in list(m.named_children()):
        if type(c).__name__ == "PPLCNetV3LearnableRepLayer":
            setattr(m, name, FusedRep(c))
        elif isinstance(getattr(c, "convolution", None), nn.Conv2d) and isinstance(getattr(c, "normalization", None), nn.BatchNorm2d):
            o = c.convolution
            n = nn.Conv2d(o.in_channels, o.out_channels, o.kernel_size, o.stride, o.padding, o.dilation, o.groups)
            w, b = conv_bn(o, c.normalization)
            n.weight.data, n.bias.data = w.detach().clone(), b.detach().clone()
            c.convolution, c.normalization = n, nn.Identity()
        else:
            fuse(c)
    return m


class Rec(nn.Module):
    """transformers 모델에서 softmax 직전 값을 꺼내 쓰는 얇은 껍데기."""

    def __init__(self, path=BASE):
        super().__init__()
        from transformers import AutoModelForTextRecognition
        self.net = fuse(AutoModelForTextRecognition.from_pretrained(path).eval())

    def logits(self, x):
        h = self.net.model(x).last_hidden_state
        return self.net.head.head(self.net.head.encoder(h).last_hidden_state)

    def forward(self, x):
        return self.logits(x).softmax(-1)


class Crops:
    def __init__(self, names: str, max_width=880):
        self.items, self.blob = [], []
        for n in names.split(","):
            n, _, rep = n.partition(":")
            k = len(self.blob)
            self.blob.append(np.memmap(ROOT / "data/crops" / f"{n}.bin", np.uint8, "r"))
            rows = [(k, *r) for r in json.loads((ROOT / "data/crops" / f"{n}.idx.json").read_text("utf-8")) if r[2] <= max_width]
            self.items += rows * int(rep or 1)
        self.enc = [[LUT[c] for c in it[4] if c in LUT] for it in self.items]

    def image(self, i):
        k, pos, size, *_ = self.items[i]
        return cv2.imdecode(self.blob[k][pos:pos + size], cv2.IMREAD_COLOR)

    def batches(self, px: int, rng: random.Random):
        """비슷한 너비끼리 묶고, 배치 하나의 총 너비를 px 안으로 맞춘다."""
        order = sorted(range(len(self.items)), key=lambda i: self.items[i][3] * rng.uniform(.9, 1.1))
        out, cur = [], []
        for i in order:
            if cur and (len(cur) + 1) * self.items[i][3] * 1.2 > px or len(cur) >= 64:
                out.append(cur)
                cur = []
            cur.append(i)
        out.append(cur)
        rng.shuffle(out)
        return out


def augment(im: np.ndarray, r: np.random.Generator, strength: float) -> np.ndarray:
    h, w = im.shape[:2]
    if r.random() < .5:
        im = cv2.resize(im, (max(16, round(w * r.uniform(.85, 1.15))), h))
    if r.random() < .25 * strength:
        s = r.uniform(.33, .75)
        im = cv2.resize(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), (im.shape[1], h), interpolation=int(r.choice([1, 2])))
    if r.random() < .2 * strength:
        im = cv2.GaussianBlur(im, (0, 0), r.uniform(.5, 1.7))
    if r.random() < .12 * strength:
        k = int(r.integers(3, 8))
        ker = np.zeros((k, k), np.float32)
        ker[k // 2] = 1
        ker = cv2.warpAffine(ker, cv2.getRotationMatrix2D((k / 2 - .5,) * 2, r.uniform(0, 180), 1), (k, k))
        im = cv2.filter2D(im, -1, ker / max(ker.sum(), 1e-6))
    x = im.astype(np.float32)
    if r.random() < .5:
        x = (x - 128) * r.uniform(.55, 1.25) + 128 + r.uniform(-40, 30)
    if r.random() < .3:
        x *= np.linspace(r.uniform(.6, 1), r.uniform(.6, 1), x.shape[1], dtype=np.float32)[None, :, None]
    if r.random() < .3:
        x += r.normal(0, r.uniform(2, 9), x.shape)
    if r.random() < .05:
        x = 255 - x
    return np.clip(x, 0, 255).astype(np.uint8)


def collate(ds: Crops, idx, strength=0.0, seed=0):
    r = np.random.default_rng(seed)
    ims = [ds.image(i) for i in idx]
    if strength:
        ims = [augment(im, r, strength) for im in ims]
    W = max(160, math.ceil(max(im.shape[1] for im in ims) / 8) * 8)
    x = np.zeros((len(ims), 3, 48, W), np.float32)
    for k, im in enumerate(ims):
        x[k, :, :, :im.shape[1]] = (im.astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)
    y = [ds.enc[i] for i in idx]
    return torch.from_numpy(x), torch.tensor([c for s in y for c in s]), torch.tensor([len(s) for s in y])


def decode(p: torch.Tensor) -> list[str]:
    out = []
    for row in p.argmax(-1).numpy():
        keep = (row > 0) & np.r_[True, row[1:] != row[:-1]]
        out.append("".join(CHARS[i] for i in row[keep]))
    return out


@torch.inference_mode()
def validate(model, ds: Crops, limit=1500):  # 묶음마다 최대 1,500줄 정도만 본다
    model.eval()
    step = max(1, len(ds.items) // limit)
    idx = sorted(range(0, len(ds.items), step), key=lambda i: ds.items[i][3])
    err = n = ok = 0
    by: dict[str, list[int]] = {}
    for b in range(0, len(idx), 32):
        x, _, _ = collate(ds, idx[b:b + 32])
        for i, t in zip(idx[b:b + 32], decode(model.logits(x))):
            g = clean(ds.items[i][4])
            e = min(edit_distance(g, clean(t)), len(g))
            err, n, ok = err + e, n + len(g), ok + (e == 0)
            d = by.setdefault(ds.items[i][5], [0, 0])
            d[0] += e == 0
            d[1] += 1
    return {"cer": round(100 * err / n, 3), "line_acc": round(100 * ok / len(idx), 2),
            "role_acc": {k: round(100 * a / b, 1) for k, (a, b) in sorted(by.items())}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", required=True, help="묶음 이름, 쉼표로 여러 개. 이름:3 은 세 번 반복")
    ap.add_argument("--val", default="val")
    ap.add_argument("--init", default="", help="시작 체크포인트(.pt). 비우면 공개 가중치")
    ap.add_argument("--init-mix", type=float, default=1.0, help="시작할 때 공개 가중치와 섞는 비율(1이면 --init 그대로)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--steps", type=int, default=2500)
    ap.add_argument("--px", type=int, default=9000, help="배치 하나의 총 너비")
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--rel-lr", type=float, default=0.0, help="0보다 크면 층마다 (이 값 × 가중치 RMS)를 학습률로 쓰고 편향은 고정한다")
    ap.add_argument("--ema", type=float, default=0.0, help="0보다 크면 가중치의 이동 평균으로 평가하고 저장한다")
    ap.add_argument("--aug", type=float, default=1.0)
    ap.add_argument("--l2sp", type=float, default=0.0, help="시작 가중치에서 멀어지지 않게 하는 벌점")
    ap.add_argument("--keep", default="", help="공개 모델의 출력을 유지할 라벨 없는 묶음(증류)")
    ap.add_argument("--keep-w", type=float, default=1.0)
    ap.add_argument("--keep-px", type=int, default=3000)
    ap.add_argument("--eval-every", type=int, default=500)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    torch.manual_seed(0)
    out = MODELS / "runs" / a.out
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.json").write_text(json.dumps(vars(a), ensure_ascii=False, indent=1), "utf-8")
    tr, vals = Crops(a.train), {n: Crops(n, 2400) for n in a.val.split(",")}

    def check():
        """첫 번째 묶음의 CER로 가장 좋은 체크포인트를 고르고, 나머지는 함께 기록만 한다."""
        r = {n: validate(model, d) for n, d in vals.items()}
        return {**r.pop(next(iter(vals))), **r}
    model = Rec()
    if a.init:
        base = {k: v.clone() for k, v in model.state_dict().items()}
        model.load_state_dict({k: base[k] * (1 - a.init_mix) + v * a.init_mix if v.is_floating_point() else v
                               for k, v in torch.load(a.init, weights_only=True)["model"].items()})
    start = {k: p.detach().clone() for k, p in model.named_parameters()} if a.l2sp else {}
    if a.keep:
        teacher, general, krng = Rec().eval().requires_grad_(False), Crops(a.keep), random.Random(7)
        kq: list = []
    decay = [p for p in model.parameters() if p.ndim > 1]
    rest = [p for p in model.parameters() if p.ndim <= 1]
    if a.rel_lr:
        # BN을 합친 뒤에는 층마다 가중치 크기가 크게 달라서, 같은 학습률이면 작은 층이 원래 값에서 너무 멀어진다(2회차: 78%).
        for p in rest:
            p.requires_grad_(False)
        groups = [{"params": [p], "weight_decay": 0, "lr": a.rel_lr * p.detach().square().mean().sqrt().item()} for p in decay]
    else:
        groups = [{"params": decay, "weight_decay": 1e-4}, {"params": rest, "weight_decay": 0}]
    opt = torch.optim.AdamW(groups, lr=a.lr)
    warm = min(200, a.steps // 10)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min((s + 1) / warm, 0.5 * (1 + math.cos(math.pi * min(1, s / a.steps))) + 0.01))
    step, best, log = 0, 1e9, open(out / "log.jsonl", "a", encoding="utf-8")

    def say(d):
        log.write(json.dumps(d, ensure_ascii=False) + "\n")
        log.flush()
        print(d, flush=True)

    if a.resume and (out / "last.pt").exists():
        s = torch.load(out / "last.pt", weights_only=True)
        model.load_state_dict(s["model"]); opt.load_state_dict(s["opt"]); sched.load_state_dict(s["sched"])
        step, best = s["step"], s["best"]
        say({"resume": step})
    else:
        say({"step": 0, "train_lines": len(tr.items), **check()})
    ema = {k: v.clone() for k, v in model.state_dict().items()} if a.ema else {}
    t0, run, seen = time.time(), 0.0, 0
    pool = ThreadPoolExecutor(3)
    epoch = step
    while step < a.steps:
        epoch += 1
        todo = iter(enumerate(tr.batches(a.px, random.Random(epoch))))
        queue = [pool.submit(collate, tr, b, a.aug, epoch * 100003 + i) for i, b in (next(todo, (0, None)) for _ in range(6)) if b]
        while queue and step < a.steps:
            x, y, yl = queue.pop(0).result()
            nxt = next(todo, None)
            if nxt:
                queue.append(pool.submit(collate, tr, nxt[1], a.aug, epoch * 100003 + nxt[0]))
            model.train()
            lp = F.log_softmax(model.logits(x), -1).transpose(0, 1)
            loss = F.ctc_loss(lp, y, torch.full((x.shape[0],), lp.shape[0]), yl, blank=0, zero_infinity=True)
            total = loss
            if start:
                total = loss + a.l2sp * sum(((p - start[k]) ** 2).sum() for k, p in model.named_parameters())
            if a.keep:
                if not kq:
                    kq = general.batches(a.keep_px, krng)
                xk = collate(general, kq.pop(), a.aug * .5, step)[0]
                with torch.no_grad():
                    t = teacher.logits(xk).softmax(-1)
                total = total + a.keep_w * F.kl_div(F.log_softmax(model.logits(xk), -1), t, reduction="none").sum(-1).mean()
            opt.zero_grad(set_to_none=True)
            total.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            opt.step()
            sched.step()
            step += 1
            if ema:
                with torch.no_grad():
                    for k, v in model.state_dict().items():
                        if v.is_floating_point():
                            ema[k].lerp_(v, 1 - a.ema)
            run, seen = run + loss.item(), seen + 1
            if step % 100 == 0:
                say({"step": step, "loss": round(run / seen, 4), "lr": round(sched.get_last_lr()[0], 7), "min": round((time.time() - t0) / 60, 1)})
                run, seen = 0.0, 0
            if step % a.eval_every == 0 or step == a.steps:
                live = {k: v.clone() for k, v in model.state_dict().items()} if ema else {}
                if ema:
                    model.load_state_dict(ema)
                v = check()
                say({"step": step, **v})
                state = {"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(), "step": step, "best": min(best, v["cer"])}
                torch.save(state, out / "last.pt")
                if v["cer"] < best:
                    best = v["cer"]
                    torch.save({"model": model.state_dict(), "step": step, "val": v}, out / "best.pt")
                if live:
                    model.load_state_dict(live)


if __name__ == "__main__":
    main()
