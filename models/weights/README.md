# medbag_rec.onnx

약봉투의 글자 줄을 읽는 인식 모델입니다.

- 원본: [PaddlePaddle/korean_PP-OCRv5_mobile_rec](https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec) (Apache-2.0, Copyright PaddlePaddle Authors)
- 바꾼 점: 직접 만든 가상 약봉투 글자로 두 번 추가 학습하고, 원본 가중치에 각 학습의 변화량을 5%와 15%만 더했습니다(1차). 여기서 일상 글자를 섞어 한 번 더 학습한 가중치를 1차와 절반씩 평균했습니다. 합성곱의 여러 갈래와 배치 정규화를 한 층으로 합쳤습니다.
- 입력: `x` (N, 3, 48, W), RGB가 아닌 BGR 순서, `픽셀 / 127.5 - 1`
- 출력: `prob` (N, W/8, 11947), CTC 확률. 글자표는 원본 모델의 `inference.yml`을 씁니다.
- SHA-256: `83e4fde429059195544116d30e77e535f6d48f309437c1ccc6d9dd38e308fcee`

학습 과정과 성능은 [실험 기록](../../docs/EXPERIMENTS.md)에 있습니다. 라이선스 전문은 [LICENSE-Apache-2.0.txt](LICENSE-Apache-2.0.txt)입니다.
