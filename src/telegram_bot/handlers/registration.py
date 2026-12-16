"""Public instructions only. Binding itself is exclusively local."""
from aiogram.types import Message
from src.telegram_bot.identity import trusted_telegram_id


async def handle_id(message: Message) -> None:
    uid = trusted_telegram_id(message)
    if uid is None:
        return
    await message.answer(
        f'Твой Telegram ID: {uid}\n\n'
        'Используй его для локальной привязки профиля администратором. '
        'Не отправляй API-ключи в чат. Сам ID не даёт права привязать профиль.',
        parse_mode=None,
    )
