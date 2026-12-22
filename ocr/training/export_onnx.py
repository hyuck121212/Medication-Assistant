"""학습한 인식기를 ONNX로 내보내고 PyTorch 출력과 같은지 확인한다.

--mix 0.7 이면 공개 가중치 30%와 학습 가중치 70%를 섞는다(WiSE-FT, arXiv 2109.01903).
"""
import argparse
import hashlib
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch

from .train_rec import Rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mix", type=float, default=1.0)
    a = ap.parse_args()
    model = Rec().eval()
    tuned = torch.load(a.ckpt, weights_only=True)["model"]
    base = model.state_dict()
    model.load_state_dict({k: (base[k] * (1 - a.mix) + v * a.mix if v.is_floating_point() else v) for k, v in tuned.items()})
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    x = torch.randn(2, 3, 48, 320)
    with torch.inference_mode():
        torch.onnx.export(model, (x,), a.out, input_names=["x"], output_names=["prob"], opset_version=17, dynamo=False,
                          dynamic_axes={"x": {0: "b", 3: "w"}, "prob": {0: "b", 1: "t"}})
        x = torch.randn(3, 3, 48, 488)
        d = np.abs(ort.InferenceSession(a.out, providers=["CPUExecutionProvider"]).run(None, {"x": x.numpy()})[0] - model(x).numpy()).max()
    print(a.out, "최대 차이", float(d), "sha256", hashlib.sha256(Path(a.out).read_bytes()).hexdigest())
    assert d < 1e-3


if __name__ == "__main__":
    main()
