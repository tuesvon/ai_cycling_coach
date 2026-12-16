import asyncio
import logging
import os
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand, User
from src.telegram_bot.config import TelegramConfig
from src.telegram_bot.handlers.start import create_start_router, handle_start
from src.telegram_bot.middlewares import UpdateDeduplicationMiddleware, ReleaseNoticeMiddleware
from src.athletes.bot_version_manager import initialize_versions
from src.telegram_bot.handlers.features import FeatureMiddleware
from src.telegram_bot.concurrency import ChatSerializationMiddleware

logger = logging.getLogger(__name__)

class TelegramRuntimeError(RuntimeError):
    """Safe Telegram runtime error."""


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(name)s | %(message)s')
    for name in ('aiogram', 'aiohttp', 'asyncio'):
        logging.getLogger(name).setLevel(logging.CRITICAL)


def create_dispatcher() -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.update.outer_middleware(UpdateDeduplicationMiddleware())
    dispatcher.update.outer_middleware(ChatSerializationMiddleware())
    dispatcher.update.outer_middleware(ReleaseNoticeMiddleware(handle_start))
    dispatcher.update.outer_middleware(FeatureMiddleware())
    dispatcher.include_router(create_start_router())
    return dispatcher


def build_bot_commands() -> list[BotCommand]:
    return [BotCommand(command='start', description='Главное меню'),
            BotCommand(command='help', description='Помощь'),
            BotCommand(command='id', description='Мой Telegram ID')]


async def verify_bot_identity(bot: Bot, config: TelegramConfig) -> User:
    try:
        identity = await bot.get_me()
    except Exception:
        raise TelegramRuntimeError('Unable to connect to Telegram API. Check the bot token and network connection.') from None
    if not identity.is_bot:
        raise TelegramRuntimeError('Telegram account is not a bot.')
    if (identity.username or '').casefold() != config.expected_username.casefold():
        raise TelegramRuntimeError('Telegram bot username does not match the configured project bot.')
    return identity


async def run_bot(config: TelegramConfig) -> None:
    try:
        async with Bot(token=config.token) as bot:
            identity = await verify_bot_identity(bot, config)
            await asyncio.to_thread(initialize_versions)
            dispatcher = create_dispatcher()
            await bot.set_my_commands(build_bot_commands())
            await bot.delete_webhook(drop_pending_updates=False)
            logger.info('Telegram bot @%s connected.', identity.username)
            logger.info('Polling started. Press Ctrl+C to stop.')
            await dispatcher.start_polling(
                bot, polling_timeout=config.polling_timeout,
                allowed_updates=list(config.allowed_updates),
                handle_signals=os.name != 'nt', close_bot_session=False,
                handle_as_tasks=True, tasks_concurrency_limit=8,
            )
    except asyncio.CancelledError:
        raise
    except TelegramRuntimeError:
        raise
    except Exception:
        raise TelegramRuntimeError('Telegram bot startup or polling failed. Check configuration and network connection.') from None
    finally:
        logger.info('Telegram bot stopped.')
