"""Resolve a fresh athlete identity from a trusted private Telegram message."""
import asyncio
from dataclasses import dataclass, field
from enum import Enum

from aiogram.enums import ChatType
from aiogram.types import Message
from src.athletes.athlete_manager import get_athlete_by_telegram_id


class AccessStatus(str, Enum):
    AUTHORIZED = 'authorized'
    UNLINKED = 'unlinked'
    INVALID = 'invalid'
    UNAVAILABLE = 'unavailable'


@dataclass(frozen=True)
class AthleteIdentity:
    status: AccessStatus
    athlete_id: str | None = field(default=None, repr=False)
    name: str | None = field(default=None, repr=False)


def trusted_telegram_id(message: Message) -> int | None:
    chat = getattr(message, 'chat', None)
    sender = getattr(message, 'from_user', None)
    if getattr(chat, 'type', None) != ChatType.PRIVATE or sender is None:
        return None
    if getattr(sender, 'is_bot', True) or getattr(message, 'sender_chat', None) is not None:
        return None
    user_id = getattr(sender, 'id', None)
    if type(user_id) is not int or not 0 < user_id <= 2**63 - 1:
        return None
    if getattr(chat, 'id', None) != user_id:
        return None
    return user_id


async def resolve_identity(message: Message) -> AthleteIdentity:
    """Never infer identity from text, usernames, chat alone or cached profiles."""
    user_id = trusted_telegram_id(message)
    if user_id is None:
        return AthleteIdentity(AccessStatus.INVALID)
    try:
        profile = await asyncio.to_thread(get_athlete_by_telegram_id, user_id)
        if profile is None:
            return AthleteIdentity(AccessStatus.UNLINKED)
        if (str(profile['telegram_id']) != str(user_id)
                or not isinstance(profile['athlete_id'], str)
                or not profile['athlete_id'].strip()
                or not isinstance(profile['name'], str)
                or not profile['name'].strip()):
            return AthleteIdentity(AccessStatus.UNAVAILABLE)
        return AthleteIdentity(AccessStatus.AUTHORIZED, profile['athlete_id'], profile['name'])
    except Exception:
        # Do not expose exception text, profile identifiers or credential material.
        return AthleteIdentity(AccessStatus.UNAVAILABLE)
