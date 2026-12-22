"""환경 변수로 바꿀 수 있는 설정. 비밀 값은 코드에 두지 않는다."""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Config:
    db_path: Path = field(default_factory=lambda: Path(os.getenv("APP_DB", ROOT / "data" / "app.sqlite3")))
    frontend: Path = ROOT / "frontend"
    cookie_secure: bool = field(default_factory=lambda: flag("COOKIE_SECURE"))      # HTTPS로 서비스할 때 켠다
    session_days: int = 30
    max_upload_mb: int = 15
    guardian_worker: bool = field(default_factory=lambda: flag("GUARDIAN_WORKER", True))
    # 실제 문자는 서버 설정(SMS_MODE=real)과 사용자의 별도 동의가 모두 있어야 나간다.
    sms_mode: str = field(default_factory=lambda: os.getenv("SMS_MODE", "mock").lower())
    solapi_key: str = field(default_factory=lambda: os.getenv("SOLAPI_API_KEY", ""), repr=False)
    solapi_secret: str = field(default_factory=lambda: os.getenv("SOLAPI_API_SECRET", ""), repr=False)
    sms_sender: str = field(default_factory=lambda: os.getenv("SMS_SENDER", ""), repr=False)
