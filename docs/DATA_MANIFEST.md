# 데이터와 모델 출처

실제 환자의 약봉투나 처방전은 모으지도 쓰지도 않았습니다. 아래 자료 가운데 저장소에 들어 있는 것은 `samples/`의 가상 약봉투와 라벨 만드는 코드뿐이고, 나머지는 스크립트로 내려받거나 만듭니다.

## 사용한 자료

| 자료 | 종류 | 용도 | 이용 조건 | 저장소 포함 |
|---|---|---|---|---|
| [건강보험심사평가원 약가마스터_의약품표준코드](https://www.data.go.kr/data/15067462/fileData.do) (기준일 2026-11-30, 312,086행) | 실제 공공데이터 | 의약품 이름 검색, 가상 약봉투의 약 이름 | 공공누리 제1유형(출처표시) | 아니요. `scripts/build_drug_db.py`로 생성 |
| 가상 약봉투 이미지 (`ocr/training/synth.py`) | 합성 | 학습, 검증, 시험 | 직접 생성. 이름·약국은 모두 가상 | 예시 3장 |
| HumynLabs Korean Receipts / Product Labels / Warning Labels ([Hugging Face](https://huggingface.co/HumynLabs)) | 실제 사진. **약봉투 아님** | 실제 촬영 환경에서 성능이 떨어지지 않는지 확인. 정답이 없는 48장은 3~5회차 증류에만 썼고, 그 회차는 최종 모델에 들어가지 않음 | CC BY 4.0 | 아니요. 사진과 정답 모두 뺌. 변환 코드와 점수만 포함 |
| 나눔고딕, 나눔명조, 고딕 A1, 고운돋움, 고운바탕, 도현, IBM Plex Sans KR, Galmuri, Noto Sans KR, 함렛, Pretendard | 글꼴 | 가상 약봉투 그리기 | SIL OFL 1.1 | 아니요. `scripts/download_fonts.py` |

### 실제 사진의 정답

사진 12장에서 222줄을 골라 Claude가 OCR 결과를 보지 않은 상태로 번호가 붙은 글자 조각을 눈으로 읽어 적었습니다. 사람 이름이 있는 줄, 잘린 줄, 손글씨, 확실하지 않은 줄은 뺐습니다. 사람이 다시 검수한 정답은 아닙니다. 개발용 5장(93줄)과 시험용 7장(129줄)은 사진 단위로 나눴습니다. 글자 상자를 PP-OCRv6 medium 검출기로 찾았기 때문에 이 자료로는 검출 재현율을 말할 수 없습니다.

## 학습·검증·시험 분리

| | 문서 | 이미지 | 배치 | 글꼴 | 약 이름 |
|---|---|---|---|---|---|
| 학습 | 2,000 | 2,000 | 줄 있는 표, 카드형, 앞면, 영수증형 | 학습용 9종 | 이름 해시 기준 80% |
| 검증 | 16 | 144 | 낱알 그림이 있는 표 | 고운바탕 | 10% |
| 시험 | 30 | 270 | 두 단, 열 순서가 다른 표, 포장 | Noto Sans KR, 함렛, Pretendard | 10% |

세 묶음은 배치, 글꼴, 약 이름이 서로 겹치지 않습니다. 같은 문서를 촬영 조건만 바꿔 만든 이미지는 모두 한 묶음에 들어갑니다. 시험 자료는 모델과 규칙을 확정한 뒤에만 채점했습니다. 다만 개발 초기에 검출 속도를 재려고 시험 이미지 6장을 검출기에 넣어 본 적이 있습니다. 그 결과로 규칙이나 모델을 바꾸지는 않았습니다.

## 사용한 모델

| 모델 | 용도 | 라이선스 |
|---|---|---|
| [PP-OCRv6 small 검출](https://huggingface.co/PaddlePaddle) | 글자 위치 찾기(그대로 사용) | Apache-2.0 |
| [korean_PP-OCRv5_mobile_rec](https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec) | 글자 인식 기준 모델이자 추가 학습의 출발점 | Apache-2.0 |
| Tesseract 5.5 `kor`/`eng` tessdata_best, EasyOCR 1.7.2 한국어, [team-lucid/trocr-small-korean](https://huggingface.co/team-lucid/trocr-small-korean) | 비교 실험 | Apache-2.0 |

내려받은 가중치의 SHA-256은 `models/SHA256SUMS.json`에 있습니다.

## 쓰지 않은 자료

| 자료 | 이유 |
|---|---|
| AI Hub 의약품·OCR 데이터 | 계정과 이용 승인이 필요 |
| mjhbest/aihub-medicine-OCR, jp1924/OCRDataPublic | AI Hub 자료를 다시 올린 것으로 보이며 라이선스 표시가 없음 |
| brainer/korean-medicine-prescription | 라이선스가 없고 실제 환자 정보일 가능성이 있음 |
| HumynLabs/Korean-Documents-Dataset | 라이선스 표시가 없음 |
| 식약처 e약은요, 낱알식별 | API는 인증키가, 파일은 이용자의 성별·나이·목적 입력이 필요. 직접 받아 `data/raw/drug/mfds/`에 넣으면 `build_drug_db.py`가 읽음 |
| JHL3/KLOCR, VARCO-VISION-2.0-1.7B-OCR | 비영리 조건 |
