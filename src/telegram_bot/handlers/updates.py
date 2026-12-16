"""Release notice gate at the Telegram transport boundary."""
import asyncio
from src.athletes import bot_version_manager as versions
from src.telegram_bot import version
from src.telegram_bot.identity import resolve_identity, trusted_telegram_id, AccessStatus
from src.telegram_bot.keyboards import BTN_CONTINUE, build_update_menu
from src.telegram_bot.text_navigation import resolve_label
from aiogram.types import ReplyKeyboardRemove

async def gate(message, resume):
    """Return True if handled. Normal routing remains unchanged otherwise."""
    if not isinstance(getattr(message, 'text', None), str):
        return False
    uid = trusted_telegram_id(message)
    if uid is None:
        return False
    # Keep /id and /help usable independently of the release notice.
    if message.text.split(maxsplit=1) and message.text.split(maxsplit=1)[0].split('@')[0] in ('/id','/help'):
        return False
    identity = await resolve_identity(message)
    if identity.status != AccessStatus.AUTHORIZED:
        return False
    try:
        pending = await asyncio.to_thread(versions.needs_notice, identity.athlete_id, uid, version.RELEASE_VERSION)
        if resolve_label(message.text) == BTN_CONTINUE:
            # Restore current menu first. A failed send must not acknowledge the release.
            if await resume(message) and pending:
                await asyncio.to_thread(versions.acknowledge, identity.athlete_id, uid, version.RELEASE_VERSION)
            return True
        if pending:
            await message.answer(version.UPDATE_TEXT, reply_markup=build_update_menu(), parse_mode=None)
            return True
        return False
    except Exception:
        # No exception text or personal details in chat/logs.
        await message.answer('Не удалось обновить интерфейс. Попробуй /start позже.', reply_markup=ReplyKeyboardRemove(), parse_mode=None)
        return True
