"""Deterministic, local workout proposals. No remote writes or LLM calls."""

FOCUSES = {
    'tempo': ('moderate', 3, 2, 8, 3),
    'темпо': ('moderate', 3, 2, 8, 3),
    'threshold': ('hard', 4, 3, 5, 3),
    'порог': ('hard', 4, 3, 5, 3),
    'vo2max': ('hard', 5, 4, 2, 3),
    'vo2 max': ('hard', 5, 4, 2, 3),
}


def build_workout(decision, minutes, zones):
    """Return segments or None if no safe matching template is available."""
    if type(minutes) is not int or not 10 <= minutes <= 240:
        raise ValueError('Invalid duration')
    today = decision['today']
    if today['decision'] != 'training':
        raise ValueError('Rest decision')
    intensity = today['intensity']
    if intensity in ('recovery', 'easy'):
        warm = min(10, minutes // 4)
        return [(warm, 1), (minutes - 2 * warm, 1 if intensity == 'recovery' else 2), (warm, 1)]
    focus = str(today.get('workout_focus', '')).strip().casefold()
    spec = FOCUSES.get(focus)
    if spec is None or spec[0] != intensity:
        return None
    _, zone, count, effort, recovery = spec
    if not all(valid_zone(zones, n) for n in (1, 2, zone)):
        return None
    warm, cool = 12, 8
    required = warm + cool + count * effort + (count - 1) * recovery
    if minutes < required:
        return None
    segments = [(warm, 1)]
    for i in range(count):
        segments.append((effort, zone))
        if i < count - 1:
            segments.append((recovery, 1))
    if minutes > required:
        segments.append((minutes - required, 2))
    segments.append((cool, 1))
    return segments


def valid_zone(zones, number):
    z = next((x for x in zones if x['zone'] == number), None)
    if z and type(z['min_watts']) is int and type(z['max_watts']) is int and 0 < z['min_watts'] <= z['max_watts']:
        return z
    return None


def render_workout(decision, minutes, zones):
    segments = build_workout(decision, minutes, zones)
    if segments is None:
        return ('Нет проверенного шаблона для рекомендованного типа, доступного времени или зон мощности. '
                'Интенсивность не заменена произвольно. Предложение не записано в календарь.')
    lines = [f'Тренировка — {minutes} мин']
    for i, (duration, number) in enumerate(segments):
        z = valid_zone(zones, number)
        target = (f"Z{number}: {z['min_watts']}–{z['max_watts']} Вт" if z else
                  'очень легко, по самочувствию' if number == 1 else 'легко, разговорный темп')
        name = 'Разминка' if i == 0 else 'Заминка' if i == len(segments)-1 else f'Блок {i}'
        lines.append(f'{name} {duration} мин: {target}')
    lines.extend(['ЧСС: конкретный целевой диапазон не рассчитан.',
                  'При ухудшении самочувствия прекрати интенсивные интервалы.',
                  'Предложение не записано в календарь.'])
    return '\n'.join(lines)
