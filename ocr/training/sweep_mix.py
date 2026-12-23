"""공개 가중치와 학습 가중치를 섞는 비율별 인식 성능(합성 검증, 실제 사진 개발용). 시험 자료는 쓰지 않는다."""
import argparse
import json

import torch

from .train_rec import ROOT, Crops, Rec, validate


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True, help="쉼표로 여러 개. 공개 가중치에서의 변화량을 각각 더한다")
    ap.add_argument("--name", required=True)
    ap.add_argument("--mix", default="0,0.3,0.5,0.7,0.85,1", help="쉼표로 여러 개. 체크포인트가 둘이면 0.2+0.1 처럼 적는다")
    ap.add_argument("--save", default="", help="마지막 조합을 이 이름의 체크포인트로 저장")
    ap.add_argument("--real", default="real_dev", help="실제 사진 줄 묶음, 쉼표로 여러 개")
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    model = Rec().eval()
    base = {k: v.clone() for k, v in model.state_dict().items()}
    tuned = [torch.load(c, weights_only=True)["model"] for c in a.ckpt.split(",")]
    val, real, rows = Crops("val", 2400), Crops(a.real, 2400), []
    for m in a.mix.split(","):
        ws = list(map(float, m.split("+")))
        model.load_state_dict({k: b + sum(w * (t[k] - b) for w, t in zip(ws, tuned)) if b.is_floating_point() else b for k, b in base.items()})
        rows.append({"mix": m, "val": validate(model, val, 700), "real_dev": validate(model, real)})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    if a.save:
        out = ROOT / "models/runs" / a.save
        out.mkdir(parents=True, exist_ok=True)
        torch.save({"model": model.state_dict(), "from": a.ckpt, "mix": m}, out / "last.pt")
    (ROOT / "reports/runs" / f"mix_{a.name}.json").write_text(json.dumps({"ckpt": a.ckpt, "rows": rows}, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
