# 약을 먹자

어르신이 약봉투를 찍으면 약 이름, 1회량, 하루 횟수, 일수를 읽어 복약 일정으로 옮겨 주는 앱입니다. 읽은 내용은 사진과 나란히 보여 주고, 사용자가 하나씩 확인한 약만 등록합니다.

![약봉투를 찍어 등록하는 화면](docs/images/screens-register.png)

## 왜 만들었나

약이 여러 개면 무엇을 언제 먹어야 하는지, 먹었는지 안 먹었는지 헷갈리기 쉽습니다. 복약 앱은 많지만 약 이름과 횟수를 직접 입력해야 해서 어르신이 시작하기 어렵습니다. 그래서 입력을 사진 한 장으로 줄이는 데서 출발했습니다.

AI-CONIC 해커톤에서 팀 **선인왕**으로 만든 프로젝트를 제가([hyuck121212](https://github.com/hyuck121212)) 혼자 이어서 다시 개발했습니다. 이 저장소의 서버, 화면, 인식 모델 학습, Android 앱 개발은 모두 제가 맡았습니다.

해커톤 당시 팀 구성은 다음과 같습니다. 팀원들의 동의를 받아 공개합니다.

| 팀원 | 담당 |
|---|---|
| 남상혁 | 팀 리더, 백엔드 |
| 신지원 | UI/UX 디자인, 문서 |
| 우효정 | 웹 프론트엔드 |
| 황선인 | Android WebView 앱 |

원본: [skeltx44/medicine_helper](https://github.com/skeltx44/medicine_helper), [skeltx44/webapp](https://github.com/skeltx44/webapp)

### 팀에서 한 것과 이후 혼자 한 것

| | 해커톤(팀) | 후속 개발(개인) |
|---|---|---|
| 약봉투 인식 | 사진을 외부 GPT API로 전송 | 서버 안에서 도는 검출·인식 모델, 직접 추가 학습 |
| 등록 | 읽는 즉시 등록, 빈 값은 기본값 | 확인한 약만 등록, 못 읽은 값은 빈칸 |
| 저장 | 서버 메모리, 브라우저 | SQLite, 사용자별 분리 |
| 보호자 알림 | 로그인하면 문자 자동 발송 | 동의한 뒤에만, 기본은 모의 발송 |
| 화면 | 기획, 디자인, 화면 흐름 | 흐름과 색은 유지하고 빈 화면 구현, 큰 글자·음성 추가 |

화면 구성과 서비스 아이디어는 팀의 결과물입니다. 무엇을 왜 바꿨는지는 [원본 분석](docs/ORIGINAL_ANALYSIS.md)에 적었습니다.

## 주요 화면

![매일 쓰는 화면](docs/images/screens-daily.png)

- **오늘의 약**: 시간대별로 묶어 한 번에 기록하고, 잘못 누르면 취소합니다.
- **복약 내역, 이달의 약**: 기간과 달력으로 봅니다. 기록이 없는 약은 "기록 없음"이라고만 표시합니다. 안 먹었다고 단정하지 않습니다.
- **챗봇**: 등록한 약과 기록만 찾아 답합니다. 증상이나 약 변경에 관한 질문은 약사와 의사에게 안내합니다. 생성 모델은 쓰지 않습니다.
- **알림**: 약 먹을 시간에 알립니다. 보호자 알림은 동의한 뒤에만 켤 수 있습니다.

![글자 크기, 또렷한 색, 직접 입력](docs/images/screens-access.png)

글자 크기 3단계, 또렷한 색, 읽어 주기를 넣었고 누르는 곳은 모두 48px 이상으로 잡았습니다.

## 구조

```mermaid
flowchart LR
  A[웹 화면<br>또는 Android 앱] -->|사진| B[Flask 서버]
  B --> C[글자 위치 찾기<br>PP-OCRv6]
  C --> D[글자 읽기<br>추가 학습한 PP-OCRv5]
  D --> E[표·문장 해석<br>+ 공식 의약품 목록 검색]
  E -->|읽은 값, 사진 위치, 확인할 곳| A
  A -->|확인한 약만| F[(SQLite)]
  F --> G[일정, 달력, 알림, 챗봇]
```

| 부분 | 기술 |
|---|---|
| 화면 | HTML, CSS, JavaScript 모듈(프레임워크 없음) |
| 서버 | Python 3.11, Flask, Waitress, SQLite |
| 인식 | ONNX Runtime, OpenCV |
| 학습 | PyTorch, Transformers |
| 앱 | Kotlin, WebView, AlarmManager |
| 시험 | pytest, Playwright, JUnit |

사진은 메모리에서만 처리하고 파일로 남기지 않습니다. 화면은 외부 서버에 아무것도 요청하지 않습니다.

## 약봉투를 읽는 방법

1. 넓은 배경 밝기로 나눠 그림자와 조명 얼룩을 줄입니다.
2. PP-OCRv6 small 모델로 글자 줄의 위치를 찾습니다.
3. 추가 학습한 인식 모델로 각 줄을 읽고 글자마다 확률을 남깁니다.
4. 표 머리글(`1회량`, `횟수`, `일수`)과 줄 기울기를 보고 숫자의 뜻을 정합니다. 표가 없으면 `1일 3회 5일분` 같은 문장에서 찾습니다.
5. 약 이름을 공식 의약품 91,012개와 비교해 비슷한 이름을 후보로 보여 줍니다. 이름을 자동으로 바꾸지는 않습니다.

확률이 낮거나, 공식 목록에 똑같은 이름이 없거나, 범위를 벗어난 숫자는 "확인 필요"로 표시합니다. 읽지 못한 칸은 비워 둡니다. `l회`를 `1회`로 고치는 식의 추측은 하지 않습니다.

### 모델을 고르고 학습한 과정

공개 모델 다섯 조합을 같은 이미지로 비교해 PP-OCRv5 한국어 인식 모델을 골랐습니다.

![엔진 비교](docs/images/chart-engines.png)

직접 만든 가상 약봉투로 추가 학습했습니다. 첫 학습 뒤 가상 이미지의 글자 오류율은 내려갔지만, 실제 사진에서는 4.1%에서 22%로 뛰었습니다. 새로 배운 만큼 원래 알던 글자를 잊은 것입니다. 어려운 예제를 더 넣은 두 번째 학습도 19%였습니다.

학습한 가중치를 그대로 쓰지 않고 공개 가중치에 변화량을 5%, 15%만 더하자, 배운 것은 남고 잊은 것은 돌아왔습니다. 학습률을 낮추고 증류를 거는 방법도 세 번 더 시도했지만, 그때마다 실제 사진에서 다시 나빠져 멈췄습니다.

![회차별 글자 오류율](docs/images/chart-rounds.png)

| 가상 약봉투 시험 270장, 약 999개 | 공개 모델 | 최종 |
|---|---:|---:|
| 이름, 횟수, 일수, 1회량이 모두 맞은 약 | 76.8% | **92.6%** |
| 약 이름 | 79.8% | 93.2% |
| 1회량 | 88.5% | 96.6% |
| 글자 오류율 | 5.14% | 2.68% |
| "또렷하게 읽음"으로 표시했는데 틀린 칸 | 0% | 0% |
| 장당 처리 시간(노트북 CPU, 중앙값) | 0.87초 | 0.82초 |

![촬영 조건별 결과](docs/images/chart-conditions.png)

학습과 시험은 배치, 글꼴, 약 이름이 겹치지 않게 나눴습니다. 회차별 숫자, 전처리 비교, 실패 사례는 [실험 기록](docs/EXPERIMENTS.md)에 있습니다.

## 실행

Python 3.11이 필요합니다. 처음 한 번만 모델(약 23MB)과 공공데이터(약 55MB)를 내려받습니다.

```powershell
git clone https://github.com/hyuck121212/Medication-Assistant.git
cd Medication-Assistant
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\download_assets.py models
.venv\Scripts\python scripts\build_drug_db.py
.venv\Scripts\python -m backend.app
```

http://localhost:5001 을 열고 가입한 뒤 `samples/` 폴더의 가상 약봉투로 시험해 볼 수 있습니다.

휴대전화 브라우저에서 카메라와 알림을 쓰려면 HTTPS가 필요합니다. HTTPS 뒤에 둘 때는 `COOKIE_SECURE=1`을 설정하세요.

<details>
<summary>Android 앱 빌드</summary>

JDK 17 이상과 Android SDK 36이 필요합니다.

```powershell
cd android
.\gradlew.bat assembleDebug
adb install app\build\outputs\apk\debug\app-debug.apk
adb reverse tcp:5001 tcp:5001
```

`adb reverse`로 휴대전화의 localhost:5001을 PC 서버에 연결합니다. 다른 주소는 `-PserverUrl=https://주소/`로 넣고, 배포용 빌드는 HTTPS 주소만 받습니다.
</details>

<details>
<summary>시험과 학습 다시 하기</summary>

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -n 4 tests
.venv\Scripts\python tests\e2e.py
```

`e2e.py`는 설치된 Edge를 씁니다. 학습과 평가 명령은 [실험 기록](docs/EXPERIMENTS.md)에 있습니다.
</details>

실제 문자 발송은 서버에 `SMS_MODE=real`과 솔라피 키를 넣고, 사용자가 화면에서 따로 동의해야 켜집니다. 둘 중 하나라도 없으면 기록함에만 남는 모의 발송입니다.

## 검증 결과와 한계

| 확인한 것 | 결과 |
|---|---|
| 서버 시험(로그인, 일정, 기록, 알림, 챗봇) | 79개 통과 |
| 인식·추출 규칙 시험 | 24개 통과 |
| 실제 브라우저와 인식 모델로 전체 흐름 | 19개 통과 |
| Android 빌드, 정적 검사, 단위 시험 | 빌드 성공, 오류 0개, 5개 통과 |

항목별 근거는 [점검표](docs/ACCEPTANCE.md)에 있습니다. 아직 확인하지 못한 것은 다음과 같습니다.

- **실제 약봉투 사진의 정확도.** 쓸 수 있는 실제 자료가 없어 위 숫자는 가상 약봉투 기준입니다. 영수증과 제품 라벨 사진 7장에서는 추가 학습 전보다 나아지지 않았습니다.
- **실제 휴대전화에서의 Android 앱.** 촬영, 정확한 시각의 알림, 재부팅 뒤 알림, 음성은 기기에서 시험하지 않았습니다.
- **실제 문자 발송.** 가짜 응답으로만 시험했습니다.
- 흐린 사진에서는 이름 한두 글자를 잘못 읽는 일이 많습니다. 글자가 빈틈없이 붙은 설명문은 통째로 놓치기도 합니다.
- 식약처의 효능과 낱알 정보는 넣지 못했습니다. 파일을 직접 받아 `data/raw/drug/mfds/`에 넣으면 읽습니다.

## 출처

- 의약품 이름: 건강보험심사평가원 [약가마스터_의약품표준코드](https://www.data.go.kr/data/15067462/fileData.do) (공공누리 제1유형)
- 인식 모델: PaddlePaddle PP-OCRv6 small 검출, korean_PP-OCRv5_mobile_rec (Apache-2.0). `models/weights/medbag_rec.onnx`는 이 모델을 추가 학습한 것입니다.
- 실제 사진 평가: HumynLabs Korean Receipts, Product Labels (CC BY 4.0)

자세한 출처와 이용 조건, 쓰지 않은 자료의 이유는 [데이터와 모델 출처](docs/DATA_MANIFEST.md)에 있습니다. 화면 기획과 원본 코드에는 팀원의 몫도 있어 이 저장소에는 별도의 오픈소스 라이선스를 붙이지 않았습니다.

이 앱은 의료기기가 아닙니다. 복용 방법은 약봉투와 약사, 의사의 안내를 따르세요.
