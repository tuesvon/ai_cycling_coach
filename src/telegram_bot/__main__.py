import asyncio
import logging
from src.telegram_bot.bot import TelegramRuntimeError, configure_logging, run_bot
from src.telegram_bot.config import TelegramConfigurationError, load_telegram_config

logger = logging.getLogger(__name__)


def main() -> int:
    configure_logging()
    try:
        asyncio.run(run_bot(load_telegram_config()))
        return 0
    except KeyboardInterrupt:
        logger.info('Shutdown requested by user.')
        return 0
    except (TelegramConfigurationError, TelegramRuntimeError) as exc:
        logger.error('%s', exc)
        return 1
    except Exception:
        logger.error('Unexpected Telegram bot error.')
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
