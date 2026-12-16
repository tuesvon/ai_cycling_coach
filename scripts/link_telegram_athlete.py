"""Local-only administrative CLI; do not expose as a web or bot endpoint."""
import argparse
import getpass
import sys
import warnings

from src.athletes import athlete_manager as manager
from src.athletes.telegram_linking import link_existing_athlete, register_local_athlete


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Локальная регистрация и привязка Telegram (только администратор).')
    modes = parser.add_subparsers(dest='mode', required=True)
    link = modes.add_parser('link', help='Привязать существующий профиль без повторного ввода ключа')
    link.add_argument('--athlete-id', required=True)
    link.add_argument('--telegram-id', required=True)
    register = modes.add_parser('register', help='Регистрация по API-ключу Intervals.icu')
    register.add_argument('--telegram-id', required=True)
    args = parser.parse_args(argv)
    try:
        uid = manager.normalize_telegram_id(args.telegram_id)
        print(f'Telegram ID: {uid}')
        if args.mode == 'link':
            print(f'Профиль: {args.athlete_id}')
        print('Сверь ID с ответом /id в личном чате нужного пользователя.')
        if input('Для подтверждения введи YES: ').strip() != 'YES':
            print('Операция отменена.'); return 2
        if args.mode == 'link':
            changed = link_existing_athlete(args.athlete_id, uid)
            print('LINK: PASSED' if changed else 'LINK: ALREADY LINKED')
        else:
            # Refuse the getpass fallback that can echo a secret to stdout.
            if not sys.stdin.isatty():
                print('Нужен интерактивный терминал для безопасного ввода ключа.'); return 2
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                key = getpass.getpass('API-ключ Intervals.icu (ввод скрыт): ')
            try:
                register_local_athlete(key, uid)
            finally:
                del key
            print('REGISTRATION: PASSED')
        print('Открой бот и отправь /start.')
        return 0
    except (KeyboardInterrupt, EOFError):
        print('\nОперация отменена.'); return 2
    except Exception:
        # Never output exception text or a traceback containing secrets.
        print('Операция не выполнена. Проверь профиль, Telegram ID, ключ и доступность базы/Intervals.icu.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
