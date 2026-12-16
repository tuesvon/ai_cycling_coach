"""Recognize menu labels without trusting message text as identity."""
import re
import unicodedata
from src.telegram_bot.keyboards import MAIN_MENU_BUTTONS, GUEST_MENU_BUTTONS, BTN_BACK, ONBOARDING_BUTTONS, BTN_CONTINUE


def normalize(text: str) -> str:
    text = unicodedata.normalize('NFKC', text).casefold().strip()
    while text and (unicodedata.category(text[0]).startswith(('S', 'M')) or text[0] == '\u200d'):
        text = text[1:].lstrip()
    return ' '.join(text.split())


_LABELS = {normalize(label): label for label in (*MAIN_MENU_BUTTONS, *GUEST_MENU_BUTTONS, BTN_BACK, *ONBOARDING_BUTTONS, BTN_CONTINUE)}


def resolve_label(text: str | None) -> str | None:
    return _LABELS.get(normalize(text)) if isinstance(text, str) else None


def looks_like_secret(text: str) -> bool:
    # Heuristic only: common opaque keys, UUIDs, bot tokens and explicit key assignments.
    value = text.strip()
    return bool(re.search(r'(?i)(?:api[_ -]?key|token|secret)\s*[:=]\s*\S+', value)
                or re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]{20,}', value)
                or re.fullmatch(r'[A-Za-z0-9_+/=-]{20,}', value))
