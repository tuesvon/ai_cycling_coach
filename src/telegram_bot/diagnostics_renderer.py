"""Display availability without inventing a provider connection status."""
from datetime import date


def local_date(value):
    return date.fromisoformat(value).strftime('%d.%m.%Y') if value else 'нет данных'


def render_diagnostics(result):
    lines = ['🔍 Результаты проверки данных', '✅ Intervals.icu: профиль подтверждён',
             f"Велотренировки за 30 дней: {result['ride_count']}",
             f"Последняя: {local_date(result['latest_ride'])}"]
    for key, title in [('power','Мощность'),('heart_rate','Пульс'),('cadence','Каденс'),('load','Нагрузка Intervals.icu'),('hrv','HRV'),('sleep','Сон'),('resting_hr','Пульс покоя')]:
        m = result['metrics'][key]
        state = {'available':'✅','stale':'⚠️','missing':'—'}[m['status']]
        lines.append(f"{state} {title}: {m['count']} записей; последняя: {local_date(m['latest'])}")
    for key,title in [('ftp','FTP'),('power_zones','Зоны мощности'),('hr_zones','Зоны ЧСС')]:
        lines.append(('✅ ' if result[key] else '— ')+title)
    lines.append('Платформы по метаданным: '+(', '.join(result['platforms']) or 'не определены'))
    lines.append('Это не подтверждение действующего подключения. Давность более 7 дней отмечена предупреждением.')
    lines.append({'ready':'✅ Профиль готов по проверенным показателям.', 'partial':'⚠️ Профиль частично готов: анализ будет ограничен отсутствующими или устаревшими данными.', 'insufficient':'⚠️ Нет недавних велотренировок. Подключи источники или импортируй тренировку.'}[result['status']])
    return '\n'.join(lines)
