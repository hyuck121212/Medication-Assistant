"""한국 시간 기준 날짜·시각. 원본은 UTC 날짜를 써서 오전 9시 이전 기록이 전날로 저장됐다."""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9), "KST")
SLOTS = ("morning", "lunch", "evening", "bedtime")
SLOT_KO = {"morning": "아침", "lunch": "점심", "evening": "저녁", "bedtime": "자기 전"}


def now() -> datetime:
    return datetime.now(KST).replace(microsecond=0)
