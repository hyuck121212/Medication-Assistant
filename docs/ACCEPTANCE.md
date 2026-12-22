# 완료 기준 점검표

근거가 있는 항목만 PASS로 적었습니다. `api`는 `tests/test_api.py`(79개), `ocr`은 `tests/test_ocr.py`(24개), `e2e`는 `tests/e2e.py`(실제 브라우저와 실제 인식 모델, 19개 항목), `android`는 Gradle 빌드와 단위 시험입니다.

## 화면과 앱 흐름

| 항목 | 결과 | 근거 |
|---|---|---|
| 원본 소스와 화면 비교 | PASS | [원본 분석](ORIGINAL_ANALYSIS.md). 원본 화면 11장을 외부 연결을 막고 직접 띄워 비교. 팀 그림이 들어 있어 저장소에는 넣지 않음 |
| 시연 영상 확인 | NOT TESTED | 발표자료의 YouTube 영상은 보지 않음. 소스와 발표자료를 기준으로 함 |
| 기존 화면의 큰 틀 유지, 웹·앱 통합 | PASS | `frontend/`, `android/`가 같은 화면을 사용 |
| 외부 주소, 자동 문자, 인증, 데이터 분리, WebView 권한 점검 | PASS | 원본 분석, api `test_users_are_separate`, `test_cross_site_blocked` |
| 촬영, 복약 내역, 오늘의 약, 이달의 약, 알림, 챗봇 | PASS | e2e |
| 큰 글자, 터치 영역, 고대비, 모바일 배치, 오류·빈 화면 | PASS | e2e(390px 폭, 가장 큰 글자에서 넘침 없음, 연결 실패 화면) |
| 사용 권한 없는 자산 제외 | PASS | 원본 그림을 쓰지 않고 새로 그림. 공개 여부는 팀원 동의가 필요 |

## 판독과 안전

| 항목 | 결과 | 근거 |
|---|---|---|
| 실제 엔진 실행과 비교 실험 | PASS | [실험 기록](EXPERIMENTS.md), `reports/runs/` |
| 원문, 위치, 신뢰도, 누락·충돌 표시, 확인·수정 화면 | PASS | ocr, e2e |
| 모호한 숫자나 실패 시 자동 등록 없음 | PASS | api `test_ocr_never_registers`, ocr `test_letters_are_not_turned_into_digits` |
| 원문에 없는 양, 횟수, 기간을 만들지 않음 | PASS | api `test_missing_or_wrong_values_are_not_filled`, ocr `test_missing_cell_is_not_filled` |
| 사진 외부 전송 없음, 서버 저장 없음 | PASS | 메모리에서만 처리(`backend/ocr_service.py`), CSP로 외부 연결 차단 |
| **실제 약봉투 사진에서의 정확도** | **NOT TESTED** | 쓸 수 있는 실제 약봉투 자료가 없음. 가상 약봉투와 일반 실사진으로만 측정 |

## 기능

| 항목 | 결과 | 근거 |
|---|---|---|
| 회원가입, 로그인, 잠금, 탈퇴 | PASS | api, e2e |
| 재시작 뒤 기록 유지 | PASS | api `test_records_survive_restart`, e2e |
| 확인한 뒤에만 시작일과 시간을 정해 등록 | PASS | e2e |
| 일정 중복, 날짜 경계, 완료 취소, 내역, 달력 | PASS | api `test_plan_counts_and_dates`, `test_early_morning_stays_on_korean_date` 등 |
| 웹 알림: 시간이 되면 한 번만, 완료한 시간대는 알리지 않음 | PASS | api `test_reminders_follow_setting_and_records`, e2e. 운영체제 알림 창은 가짜로 바꿔 호출만 확인 |
| 보호자 알림: 동의, 모의 발송, 중복 방지 | PASS | api `test_guardian_*` |
| 보호자에게 실제 문자 발송 | NOT TESTED | 가짜 응답으로 요청 형식만 확인. 실제 번호로 보낸 적 없음 |
| 챗봇: 기록과 공식 목록만 답하고 조언은 거절 | PASS | api `test_chat_*`, e2e |
| 안드로이드 앱 빌드 | PASS | `assembleDebug`, `lintDebug` 오류 0개 |
| 안드로이드 알림 시간 계산 | PASS | 단위 시험 5개 |
| 실제 기기·에뮬레이터에서 촬영, 알림, 재부팅, 음성 | NOT TESTED | 에뮬레이터 이미지가 없고 연결된 기기가 없음 |

## 저장소

| 항목 | 결과 | 근거 |
|---|---|---|
| 독립 저장소(상위 Git 없음, 원본 이력 없음) | PASS | 프로젝트 폴더에서 새로 `git init` |
| API 키, 환자 정보, 원본 자료 제외 | PASS | 커밋 전체를 검색해 확인 |
| 새로 복제한 폴더에서 설치와 실행 | PASS | 새 폴더에 복제해 README 명령으로 설치, 서버 실행, 시험 102개 통과(가상 이미지 묶음이 필요한 1개는 건너뜀), e2e 19개, Android 빌드 |
| 팀원의 공개 동의 | NOT TESTED | 공개 전에 확인 필요 |
| 원격 저장소 생성과 업로드 | PASS | 소유자 승인 뒤 비공개로 업로드. 공개 전환은 팀원 동의 뒤 결정 |
