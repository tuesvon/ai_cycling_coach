import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping
from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / '.env'
EXPECTED_BOT_USERNAME = 'AICyclingTrainerBot'
TOKEN_PATTERN = re.compile(r'^[1-9]\d*:[A-Za-z0-9_-]+$')

class TelegramConfigurationError(RuntimeError):
    """Safe Telegram configuration error."""

@dataclass(frozen=True)
class TelegramConfig:
    token: str = field(repr=False)
    expected_username: str = EXPECTED_BOT_USERNAME
    polling_timeout: int = 30
    allowed_updates: tuple[str, ...] = ('message',)


def load_telegram_config(env_file: Path | str | None = None,
                         environ: Mapping[str, str] | None = None) -> TelegramConfig:
    path = Path(env_file) if env_file is not None else DEFAULT_ENV_FILE
    environment = os.environ if environ is None else environ
    file_values = dotenv_values(path, interpolate=False, encoding='utf-8-sig') if path.is_file() else {}
    token = str(environment.get('TELEGRAM_BOT_TOKEN', file_values.get('TELEGRAM_BOT_TOKEN')) or '').strip()
    if not token:
        raise TelegramConfigurationError('TELEGRAM_BOT_TOKEN is not configured.')
    if not TOKEN_PATTERN.fullmatch(token):
        raise TelegramConfigurationError('TELEGRAM_BOT_TOKEN has an invalid format.')
    return TelegramConfig(token=token)
