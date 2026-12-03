"""
Детерминированная проверка отчёта Gemma по контексту Python-аналитики.

Модуль не пытается оценивать стиль или скрытые рассуждения модели.
Он проверяет только утверждения, для которых в контексте есть
однозначный источник, и отдельно помечает непроверяемые утверждения.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from datetime import date
from typing import Any


VALIDATED = "validated"
VALIDATION_WARNING = "validation_warning"
VALIDATION_FAILED = "validation_failed"

_NUMBER = r"[-+]?\d+(?:[.,]\d+)?"
_DATE_PATTERNS = (
    re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4})(?!\d)"),
)
_RUSSIAN_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _walk(value: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk(child, path + (str(key),))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, path + (str(index),))
    else:
        yield path, value


def _normalized_text(text: str) -> str:
    return (
        text.lower()
        .replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("\u00a0", " ")
        .replace(r"\_", "_")
    )


def _parse_number(raw: str) -> float:
    return float(raw.replace(",", "."))


def _close(actual: float, expected: float, *, absolute: float = 0.75, relative: float = 0.015) -> bool:
    return abs(actual - expected) <= max(absolute, abs(expected) * relative)


def _add_issue(
    bucket: list[dict[str, Any]],
    code: str,
    message: str,
    *,
    evidence: str | None = None,
    source: str | None = None,
) -> None:
    issue: dict[str, Any] = {"code": code, "message": message}
    if evidence is not None:
        issue["evidence"] = evidence[:240]
    if source is not None:
        issue["source"] = source
    bucket.append(issue)


def _numeric_values(
    context: dict[str, Any],
    key_names: set[str],
    *,
    path_contains_any: set[str] | None = None,
) -> list[tuple[float, str]]:
    found = []
    for path, value in _walk(context):
        if not path or path[-1] not in key_names:
            continue
        if path_contains_any and not (set(path) & path_contains_any):
            continue
        number = _number(value)
        if number is not None:
            found.append((number, ".".join(path)))
    return found


def _validate_labeled_number(
    text: str,
    context: dict[str, Any],
    *,
    pattern: re.Pattern[str],
    field_names: set[str],
    label: str,
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    absolute_tolerance: float = 0.75,
    path_contains_any: set[str] | None = None,
) -> int:
    matches = list(pattern.finditer(text))
    if not matches:
        return 0

    sources = _numeric_values(
        context,
        field_names,
        path_contains_any=path_contains_any,
    )
    checked = 0
    for match in matches:
        claimed = _parse_number(match.group("value"))
        evidence = match.group(0)
        if not sources:
            _add_issue(
                warnings,
                f"{label}_not_verifiable",
                f"В отчёте указано значение «{evidence}», но в контексте нет соответствующего исходного показателя.",
                evidence=evidence,
            )
            continue

        checked += 1
        if not any(_close(claimed, value, absolute=absolute_tolerance) for value, _ in sources):
            source_values = ", ".join(
                f"{value:g} ({path})" for value, path in sources[:5]
            )
            _add_issue(
                errors,
                f"{label}_mismatch",
                f"Значение «{evidence}» не совпадает с показателями Python: {source_values}.",
                evidence=evidence,
            )
    return checked



def _validate_ftp(text, context, errors, warnings):
    """Absolute FTP and average workout power / FTP are different quantities."""
    ftp = _number((context.get("ftp_info") or {}).get("ftp"))
    power = _number(((context.get("structural") or {}).get("load_profile") or {}).get("average_power"))
    absolute = relative = 0
    absolute_pattern = re.compile(
        r"\b(?:ftp\b(?!\s*/\s*кг)|функциональн\w+\s+порог\w*)"
        r"(?:(?!\bftp\b)[^\d\n%!?;.]){0,60}?(?P<value>" + _NUMBER + r")"
        r"(?!\d|[.,]\d)\s*(?:(?:вт|w)\b(?!\s*/)|(?=$|[;.!?\n)]))", re.M)
    ratio_after = re.compile(
        r"\bftp\s*[:=\-]?\s*(?:составил\w*\s*)?(?P<value>" + _NUMBER + r")\s*%")
    ratio_before = re.compile(
        r"(?P<value>" + _NUMBER + r")\s*%\s*(?:от\s+)?(?:вашего\s+)?ftp\b")
    for raw_line, history, _, _ in _report_lines(text, context):
        line = raw_line.replace("**", "").replace("`", "")
        for m in absolute_pattern.finditer(line):
            if re.search(r'к весу|на кг|на килограмм|/\s*(?:кг|kg)', m.group()):
                continue
            value = _parse_number(m.group('value'))
            if ftp is None or ftp <= 0:
                _add_issue(warnings, 'ftp_not_verifiable', 'FTP на дату тренировки недоступен.', evidence=m.group())
                continue
            absolute += 1
            if not _close(value, ftp, absolute=1.0):
                _add_issue(errors, 'ftp_mismatch', f'FTP {value:g} Вт не соответствует Python: {ftp:g} Вт.', evidence=m.group(), source='ftp_info.ftp')
        if history:
            continue
        # A percentage attached to an individual effort is not a workout mean.
        # Split sentences without splitting decimal numbers.
        for clause in re.split(r'(?<=[.!?])\s+(?=[а-яa-z])|;', line):
            workout_mean = bool(re.search(r'средн\w*\s+(?:мощност\w*|процент\w*)|процент\w*\s+(?:средн\w*\s+)?мощност|average\s+power', clause))
            if re.search(r'нормализованн\w*\s+мощност|normalized\s+power|максимальн\w*\s+мощност', clause) and not re.search(r'средн\w*\s+мощност', clause):
                continue
            effort = bool(re.search(r'\b(?:сегмент|интервал|усили[еяй]|блок|отрезок)\w*', clause))
            if effort and not re.search(r'всей тренировк|за всю тренировку|за тренировку', clause):
                continue
            # Explicit average-power scope, or a statement about the whole workout.
            if not workout_mean and not re.search(r'тренировк\w*[^.!?]{0,100}(?:на уровне|выполнял\w*|составил\w*)', clause):
                continue
            matches = list(ratio_after.finditer(clause)) + list(ratio_before.finditer(clause))
            seen = set()
            for m in matches:
                span = m.span('value')
                if span in seen:
                    continue
                seen.add(span)
                if ftp is None or ftp <= 0 or power is None or power < 0:
                    _add_issue(warnings, 'ftp_average_power_percent_not_verifiable', 'Нет FTP или средней мощности всей тренировки.', evidence=m.group())
                    continue
                relative += 1
                raw = m.group('value')
                expected = power / ftp * 100
                # Allow 0.01 percentage point for rounding of input average power.
                tolerance = max(0.01, 0.5 * 10 ** (-len(raw.replace(',', '.').partition('.')[2])) + 1e-8)
                if abs(_parse_number(raw) - expected) > tolerance:
                    _add_issue(errors, 'ftp_average_power_percent_mismatch',
                               f'Процент средней мощности от FTP: Python {expected:.2f}%, а не {raw}%.',
                               evidence=m.group(), source='structural.load_profile.average_power / ftp_info.ftp')
    return absolute, relative

def _collect_dates(context: dict[str, Any]) -> set[date]:
    dates: set[date] = set()
    for path, value in _walk(context):
        if not path or path[-1] not in {
            "start_date", "candidate_start_date", "date", "activity_date"
        }:
            continue
        if not isinstance(value, str):
            continue
        candidate = value[:10]
        try:
            dates.add(date.fromisoformat(candidate))
        except ValueError:
            continue
    return dates


def _extract_report_dates(text: str, workout_year: int | None) -> list[tuple[date, str]]:
    result: list[tuple[date, str]] = []
    for pattern in _DATE_PATTERNS:
        for match in pattern.finditer(text):
            try:
                if len(match.groups()) == 3 and len(match.group(1)) == 4:
                    parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                else:
                    parsed = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
            except ValueError:
                continue
            result.append((parsed, match.group(0)))

    if workout_year is not None:
        month_pattern = re.compile(
            r"(?<!\d)(\d{1,2})\s+("
            + "|".join(_RUSSIAN_MONTHS)
            + r")(?![а-я])",
            re.IGNORECASE,
        )
        for match in month_pattern.finditer(text):
            try:
                parsed = date(
                    workout_year,
                    _RUSSIAN_MONTHS[match.group(2).lower()],
                    int(match.group(1)),
                )
            except ValueError:
                continue
            result.append((parsed, match.group(0)))
    return result


def _validate_historical_dates(
    text: str,
    context: dict[str, Any],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> int:
    history_text = "\n".join(line for line, history, source, _ in _report_lines(text, context)
                             if history and not isinstance(source, tuple))
    if not re.search(r"сравнен|истори|аналог|прошл(?:ой|ую|ых)\s+трен", history_text):
        return 0

    workout = context.get("workout") or {}
    workout_date = None
    raw_workout_date = workout.get("start_date")
    if isinstance(raw_workout_date, str):
        try:
            workout_date = date.fromisoformat(raw_workout_date[:10])
        except ValueError:
            pass

    allowed = _collect_dates(context)
    report_dates = _extract_report_dates(
        text,
        workout_date.year if workout_date else None,
    )
    checked = 0
    for reported_date, raw in report_dates:
        position = text.find(raw)
        nearby = text[max(0, position - 120):position + len(raw) + 120]
        if not re.search(r"сравнен|истори|аналог|прошл\w* трен", nearby):
            continue

        # Дата самой анализируемой тренировки допустима, но не считается аналогом.
        if reported_date in allowed:
            checked += 1
            continue
        # Упоминание даты в историческом разделе должно подтверждаться контекстом.
        _add_issue(
            errors,
            "historical_date_not_found",
            f"Дата «{raw}» в историческом сравнении отсутствует среди дат переданных Python аналогов.",
            evidence=raw,
        )
    ordered_dates = any(_ordered_historical_comparison(line.replace("**", "").replace("`", ""), context, [], []) is not None
                        for line in history_text.splitlines())
    if not ordered_dates and not _extract_report_dates(history_text, workout_date.year if workout_date else None):
        absence_pattern = re.compile(
            r'(?:невозможно|нельзя|не удалось)\s+(?:провести|выполнить)[^\n.]{0,60}сравнен'
            r'|(?:не найдено|нет|не обнаружено)\s+сопоставим\w*\s+(?:историческ\w*\s+)?(?:трениров|аналог)'
            r'|(?:историческ\w*|аэробн\w*)[\w\s]{0,30}сравнени\w*[^\n.]{0,35}(?:недоступ\w*|невозмож\w*)'
            r'|(?:не найдено|нет|отсутствуют)\s+сопоставим\w*[^\n.]{0,45}(?:трениров|аналог)'
            r'|(?:историческ\w*|аэробн\w*)[\w\s]{0,30}сравнени\w*[^\n.]{0,45}не\s+(?:проводил\w*|выполнял\w*|доступн\w*)'
            r'|(?:нет|отсутствуют|не предоставлено достаточно|недостаточно)\s+данн\w*[^\n.]{0,100}(?:сравнен|историческ\w*\s+аналог)'
            r'|не обнаружено подходящ\w*[^\n.]{0,60}сегмент\w*[^\n.]{0,40}сравнен'
            r'|(?:не найдено|не обнаружено)\s+сопоставим\w*[^\n.]{0,80}(?:историческ\w*|трениров)'
            r'|невозможно[^\n.]{0,150}сравнит\w*\s+с\s+историческ\w*\s+трениров'
            r'|(?:нет|не предоставлено достаточно|недостаточно)\s+данн\w*[^\n.]{0,150}историческ\w*\s+аналог'
        )
        comparable = any(kind in ('interval', 'aerobic') for _, _, kind in _historical_rows(context))
        # Do not suppress a warning for a positive historical comparison merely
        # because another sentence says that some other metric is unavailable.
        claims = [line for line in history_text.splitlines()
                  if not _section_heading(line) and _HISTORY_MARKER.search(line)
                  and not re.fullmatch(r"(?:[-*+ ]*)\*\*[^*]+\*\*\s*:?[ ]*", line)
                  and not re.search(r"^#{1,6}\s", line)]
        if (claims and not comparable and all(absence_pattern.search(line) for line in claims)
                and not re.search(r'выше|ниже|сопоставлено|показывает|подтверждает|сходная динамика', "\n".join(claims))):
            return checked
        _add_issue(
            warnings,
            "historical_dates_not_explicit",
            "В отчёте есть историческое сравнение, но явные даты аналогов не обнаружены; проверить атрибуцию автоматически нельзя.",
        )
    return checked


def _has_negation(text: str, start: int) -> bool:
    prefix = text[max(0, start - 90):start]
    # Отрицание учитывается только в том же предложении,
    # чтобы соседняя фраза не отменяла положительное утверждение.
    prefix = re.split(r"[.!?\n]", prefix)[-1]
    return bool(
        re.search(
            r"\bне\b|нельзя|невозможно|не доказыва|не доказ|не означает|не свидетельств",
            prefix,
        )
    )


def _validate_unsupported_fitness_claims(
    text: str,
    context: dict[str, Any],
    errors: list[dict[str, Any]],
) -> int:
    patterns = (
        re.compile(r"\b(?:физическ\w+\s+)?форм\w*\s+(?:заметно\s+)?(?:улучшил\w*|ухудшил\w*|выросл\w*|снизил\w*)"),
        re.compile(r"\b(?:рост|улучшение|ухудшение|снижение)\s+(?:физическ\w+\s+)?форм\w*"),
        re.compile(r"\bftp\s+(?:вырос|повысил\w*|снизил\w*|улучшил\w*)"),
    )
    if context.get("fitness_change") is not None:
        return 0

    count = 0
    for pattern in patterns:
        for match in pattern.finditer(text):
            if _has_negation(text, match.start()):
                continue
            _add_issue(
                errors,
                "unsupported_fitness_claim",
                "Отчёт делает вывод об изменении физической формы/FTP, хотя Python не рассчитал fitness_change.",
                evidence=match.group(0),
            )
            count += 1
    return count


# Дрейф — свойство одного непрерывного сегмента, а не произвольное
# число из дерева контекста. Исторический кандидат имеет свой источник.
_DRIFT_ANCHOR = r'(?:дрейф\w*|\bdrift\b)'
_DRIFT_SIGN_WORD = r'(?:положительн\w*|отрицательн\w*|нулев\w*)'
_DRIFT_NUMBER = re.compile(
    _DRIFT_ANCHOR
    + r'(?:(?!,\s|\b(?:ef|чсс|ftp|мощност\w*|пульс\w*)\b)[^%!?;]){0,80}?'
    + r'(?P<value>' + _NUMBER + r')\s*%'
)
_DRIFT_NUMBER_REVERSE = re.compile(
    r'(?P<value>' + _NUMBER + r')\s*%\s*\)?\s*(?:аэробн\w*\s+)?' + _DRIFT_ANCHOR
)
_DRIFT_SIGN_BEFORE = re.compile(
    r'(?P<word>' + _DRIFT_SIGN_WORD + r')\s+'
    r'(?:(?:аэробн\w*|процент\w*|величин\w*|значени\w*)\s+){0,3}' + _DRIFT_ANCHOR
)
_DRIFT_SIGN_AFTER = re.compile(
    _DRIFT_ANCHOR + r'(?:\s+эффективност\w*)?'
    r'(?:\s*[:=,-]\s*|\s+)(?:(?:не\s+)?(?:явля\w*|был\w*|оказал\w*)\s+)?'
    r'(?:не\s+)?(?P<word>' + _DRIFT_SIGN_WORD + r')'
    r'|' + _DRIFT_ANCHOR
    + r'[^;!?]{0,80}?(?:явля\w*|был\w*|оказал\w*)\s+(?:не\s+)?'
    r'(?P<word_late>' + _DRIFT_SIGN_WORD + r')'
)
_DRIFT_WHOLE_SCOPE = re.compile(
    r'(?:вс[её]й|целой|вс[юеё]|за всю|по всей|в целом по)\s+тренировк\w*'
    r'|тренировк\w*\s+в целом|(?:первой|второй|обеих)\s+половин\w*\s+тренировк\w*'
    r'|за тренировку|(?:общ(?:ий|его|ему)|суммарн\w*)\s+(?:аэробн\w*\s+)?дрейф\w*'
    r'|дрейф\w*\s+(?:(?:текущ\w*|данн\w*)\s+)?тренировк\w*'
)
_DRIFT_SCOPE_NEGATED = re.compile(
    r'не\s+(?:относится|характеризует|описывает|доказывает|означает|распространяется|является)'
    r'|(?:а\s+)?не\s+(?:вс[её]й|всю|за всю|по всей|для всей|во второй половине)\s+тренировк\w*'
)
_DRIFT_UNAVAILABLE = re.compile(
    _DRIFT_ANCHOR + r'[^;!?]{0,45}?(?:не\s+(?:был\w*\s+)?(?:рассчитан\w*|доступ\w*)|недоступ\w*|не определ[её]н\w*)'
    r'|(?:нет|недостаточно)\s+(?:пригодных\s+)?данных\s+для\s+(?:оценки|расч[её]та)\s+(?:аэробн\w*\s+)?' + _DRIFT_ANCHOR
    + r'|данн\w*\s+(?:о|об|по)\s+(?:аэробн\w*\s+)?' + _DRIFT_ANCHOR + r'\s+(?:нет|отсутству\w*|недоступ\w*)'
    r'|не (?:найден\w*|обнаружен\w*)[^;!?]{0,100}сегмент\w*[^;!?]{0,50}для (?:оценки|расч[её]та|(?:детальн\w*\s+)?анализа)[^;!?]{0,35}' + _DRIFT_ANCHOR
)
_DRIFT_ZERO_CLAIM = re.compile(
    _DRIFT_ANCHOR + r'\s+(?:отсутствует|равен нулю|не наблюдался|не выявлен)'
)
_DRIFT_EF_DIRECTION = re.compile(
    r'(?:\bef\b|отношени\w*\s+мощности\s+к\s+чсс|эффективност\w*)'
    r'[^;!?]{0,70}?(?P<direction>не изменил\w*|выше|ниже|увелич\w*|сниз\w*|повыс\w*|уменьш\w*|вырос\w*|упал\w*)'
)
_DRIFT_QUALITY_OVERSTATEMENT = re.compile(
    r'без ограничени\w*|полност\w* достовер\w*'
    r'|(?:абсолютно|однозначно) (?:достовер\w*|подтвержда\w*)|\bполное покрытие\b'
)
_DRIFT_FITNESS_INFERENCE = re.compile(
    r'(?:доказыва\w*|свидетельству\w*|подтвержда\w*)\s+(?:о\s+)?'
    r'(?:рост\w*|улучш\w*|ухудш\w*|повыш\w*|сниж\w*)\s+'
    r'(?:(?:аэробн\w*|физическ\w*)\s+)?'
    r'(?:форм\w*|выносливост\w*|тренированност\w*|устойчивост\w* к усталости)'
)
_DRIFT_DIFF_LABEL = re.compile(
    r'(?:разниц\w*|различ\w*|изменени\w*)[^;!?]{0,30}дрейф|'
    r'дрейф\w*[^;!?]{0,35}(?:выше|ниже|больше|меньше)\s+на'
)
_DRIFT_PP = re.compile(r'\bп\.?\s*п\.?\b|процентн\w*\s+пункт\w*')
_DRIFT_HISTORY_SCOPE = re.compile(
    r'аналог\w*|истори\w*|прошл\w*\s+тренировк\w*|предыдущ\w*\s+тренировк\w*'
)
_DRIFT_CURRENT_SCOPE = re.compile(
    r'(?:текущ\w*|анализируем\w*|референсн\w*)\s+(?:тренировк\w*|сегмент\w*)'
)


def _drift_sign(value):
    return 'negative' if value < 0 else 'positive' if value > 0 else 'zero'


def _drift_sources(context):
    """Возвращает только сегменты текущей тренировки и кандидатов истории."""
    current = []
    historical = {}
    segments = [seg for seg in (context.get('aerobic') or {}).get('segments') or [] if isinstance(seg, dict)]
    if segments and all(isinstance(seg.get('analysis_start'), str) and seg.get('analysis_start') for seg in segments):
        # Compact context preserves UTC ISO timestamps; synthetic fixtures without
        # timestamps deliberately retain the supplied segment order.
        segments = sorted(segments, key=lambda seg: seg['analysis_start'])
    for seg in segments:
        drift = seg.get('drift') or {}
        status = drift.get('status')
        value = _number(drift.get('drift_percent')) if status in ('ok', 'partial') else None
        current.append((seg.get('segment_id'), value, status))
    for row, _, kind in _historical_rows(context):
        if kind != 'aerobic':
            continue
        for pair in row.get('pairs') or []:
            seg = pair.get('candidate') or {}
            status = seg.get('drift_status')
            value = _number(seg.get('drift_percent')) if status in ('ok', 'partial') else None
            item = (seg.get('segment_id'), value, status)
            bucket = historical.setdefault(row['activity_id'], [])
            if item not in bucket:
                bucket.append(item)
    return current, historical


def _drift_select_segments(clause, sources, *, chronological=True):
    """Не подставляет первый сегмент, если явно назван другой или неизвестный."""
    ids = {str(sid).lower(): sid for sid, _, _ in sources if sid is not None}
    named = {sid for label, sid in ids.items()
             if re.search(r'(?<!\w)' + re.escape(label) + r'(?!\w)', clause)}
    raw_ids = set(re.findall(r'\b(?:aerobic|seg|segment)[_-][a-z0-9_-]+\b', clause))
    raw_ids.discard('segment_id')
    raw_ids.update(re.findall(r'\bsegment_id\s*[:=]\s*([a-z0-9_-]+)', clause))
    unknown = bool(raw_ids - ids.keys())
    numbers = set(re.findall(r'сегмент\w*\s*(?:№\s*)?(\d+)\b', clause))
    ordinals = {'перв': '1', 'втор': '2', 'треть': '3', 'четверт': '4', 'пят': '5'}
    for prefix, number in ordinals.items():
        if re.search(r'\b' + prefix + r'\w*\s+(?:аэробн\w*\s+)?сегмент\w*', clause):
            if chronological:
                index = int(number) - 1
                if index >= len(sources) or sources[index][0] is None:
                    unknown = True
                else:
                    sid = sources[index][0]
                    if named and named != {sid}:
                        unknown = True
                    named.add(sid)
            else:
                numbers.add(number)
    for number in numbers:
        matches = {sid for label, sid in ids.items()
                   if re.search(r'(?:^|[_-])0*' + re.escape(number) + r'$', label)}
        if len(matches) != 1:
            unknown = True
        named.update(matches)
    if re.search(r'\bпоследн\w*\s+(?:аэробн\w*\s+)?сегмент\w*', clause):
        # Current segments are ordered by time in compact context. Historical
        # pair examples are not a complete chronological list.
        if chronological and sources and sources[-1][0] is not None:
            last = sources[-1][0]
            if named and named != {last}:
                unknown = True
            named.add(last)
        else:
            unknown = True
    return [s for s in sources if s[0] in named] if named else sources, bool(named), unknown


def _drift_declared_signs(clause):
    """Знак числа и слово «положительный»/«отрицательный» — разные факты."""
    found = set()
    for pattern in (_DRIFT_SIGN_BEFORE, _DRIFT_SIGN_AFTER):
        for match in pattern.finditer(clause):
            key = 'word' if match.group('word') is not None else 'word_late'
            start = match.start(key)
            if start in found:
                continue
            found.add(start)
            word = match.group(key)
            sign = ('negative' if word.startswith('отрицательн') else
                    'positive' if word.startswith('положительн') else 'zero')
            negated = bool(re.search(r'\bне\s+(?:(?:явля\w*|был\w*|оказал\w*)\s+)?$', clause[:start]))
            yield sign, negated


def _validate_drift(text, context, errors, warnings):
    """Проверяет распознаваемые утверждения о дрейфе, не весь смысл текста.

    Связь между предложениями ограничена одним абзацем/строкой Markdown.
    Неоднозначные числовые утверждения блокируются вместо угадывания источника.
    """
    current, historical = _drift_sources(context)
    numeric_checked = 0
    semantic_checked = 0
    section_history = False
    numeric_current = set()
    qualitative_current = set()
    unavailable_current = 0

    def issue(code, message, evidence):
        _add_issue(errors, code, message, evidence=evidence)

    for line, in_history, activity_id, _ in _report_lines(text, context):
        if _section_heading(line):
            section_history = bool(_DRIFT_HISTORY_SCOPE.search(line)) and not _PROGRESSION_MARKER.search(line)
            continue
        clean = line.replace('**', '').replace('`', '').replace('\\_', '_')
        previous = None  # (source_key, segment, reported_value)
        pending = None   # (source_key, segment_id, declared_sign, negated)
        # Точка в десятичной дроби/дате не разделяет предложения.
        for clause in re.split(r'\.(?=\s|$)|[!?;]', clean):
            clause = clause.strip()
            if not clause:
                continue
            has_drift = bool(re.search(_DRIFT_ANCHOR, clause))
            has_ef = bool(re.search(r'\bef\b|эффективност\w*|отношени\w*\s+мощности\s+к\s+чсс', clause))
            history_claim = (section_history or (in_history and activity_id is not None and not isinstance(activity_id, tuple))
                             or bool(_DRIFT_HISTORY_SCOPE.search(clause)))
            if isinstance(activity_id, tuple) or _PROGRESSION_MARKER.search(clause) or (_DRIFT_CURRENT_SCOPE.search(clause) and not _DRIFT_HISTORY_SCOPE.search(clause)):
                history_claim = False
            source_key = ('historical', activity_id) if history_claim else ('current', None)
            sources = historical.get(activity_id, []) if history_claim else current
            if previous is not None and previous[0] != source_key:
                previous = None
            if pending is not None and pending[0] != source_key:
                pending = None

            # Историческая разница в п.п. проверяется прежним валидатором
            # сравнений. Проценты абсолютного дрейфа к ней не относятся.
            if has_drift and (_DRIFT_DIFF_LABEL.search(clause) or _DRIFT_PP.search(clause)):
                if re.search(_NUMBER + r'\s*%', clause) and _DRIFT_DIFF_LABEL.search(clause):
                    issue('drift_difference_unit_mismatch', 'Разница аэробного дрейфа должна быть выражена в процентных пунктах.', clause)
                    previous = pending = None
                    continue
                if _DRIFT_PP.search(clause) and not re.search(_NUMBER + r'\s*%', clause):
                    previous = pending = None
                    continue

            selected, explicit, unknown = _drift_select_segments(clause, sources, chronological=not history_claim)
            if unknown and (has_drift or (has_ef and previous is not None)):
                issue('drift_segment_attribution_mismatch', 'Указанный сегмент не найден однозначно в выбранном источнике.', clause)
                selected = []
            elif not explicit and previous is not None and previous[1] in sources:
                selected = [previous[1]]
            whole_scope = bool(_DRIFT_WHOLE_SCOPE.search(clause))
            scope_negated = bool(_DRIFT_SCOPE_NEGATED.search(clause))
            unavailable = bool(_DRIFT_UNAVAILABLE.search(clause))
            matches = list(_DRIFT_NUMBER.finditer(clause)) or list(_DRIFT_NUMBER_REVERSE.finditer(clause))
            signs = list(_drift_declared_signs(clause)) if has_drift else []
            value = None
            matched = None

            if has_drift and whole_scope and not scope_negated and not (unavailable and not matches):
                issue('drift_scope_mismatch', 'Дрейф сегмента нельзя переносить на всю тренировку.', clause)

            if matches:
                if not (explicit or previous is not None or re.search(r'сегмент\w*|\bsegment\b', clause)):
                    issue('drift_scope_mismatch', 'Для абсолютного дрейфа необходимо указать сегмент, а не неуточнённый итог тренировки.', clause)
                if len(matches) > 1 or (explicit and len(selected) != 1):
                    issue('drift_segment_attribution_mismatch', 'Числовые утверждения о разных сегментах должны быть раздельными.', clause)
                for match in matches:
                    raw = match.group('value')
                    value = _parse_number(raw)
                    numeric_checked += 1
                    valid = [s for s in selected if s[1] is not None]
                    candidates = [s for s in valid if _drift_sign(s[1]) == _drift_sign(value)
                                  and _difference_value_matches(raw, value, s[1])]
                    if not valid:
                        issue('drift_availability_mismatch', 'Для указанного источника дрейф не рассчитан или источник не установлен.', clause)
                    elif not candidates:
                        issue('drift_value_mismatch', 'Значение дрейфа не совпадает с выбранным источником.', clause)
                        if any(s[1] is not None and _drift_sign(s[1]) == _drift_sign(value)
                               and _difference_value_matches(raw, value, s[1]) for s in sources if s not in selected):
                            issue('drift_segment_attribution_mismatch', 'Число относится к другому сегменту.', clause)
                    elif len(candidates) != 1 or len(selected) != 1:
                        issue('drift_segment_attribution_mismatch', 'Не указан однозначный сегмент для значения дрейфа.', clause)
                    else:
                        matched = candidates[0]
                if pending is not None:
                    _, pending_id, declared, negated = pending
                    if (not explicit or pending_id in {s[0] for s in selected}) and ((_drift_sign(value) == declared) == negated):
                        issue('drift_direction_mismatch', 'Словесное направление в предыдущей фразе противоречит знаку дрейфа.', clause)
                    pending = None
                if matched is not None:
                    if not history_claim and not unknown and not whole_scope:
                        numeric_current.add(matched[0])
                    previous = (source_key, matched, value)
                else:
                    previous = None
            elif has_drift and not unknown and len(selected) == 1 and selected[0][1] is not None:
                matched = selected[0]
                value = matched[1]
                if explicit or previous is not None:
                    previous = (source_key, matched, value)
            elif not has_drift and has_ef and previous is not None and not explicit and not unknown:
                _, matched, value = previous

            if has_drift and _DRIFT_ZERO_CLAIM.search(clause) and not unavailable:
                if len(selected) != 1 or selected[0][1] != 0:
                    issue('drift_availability_mismatch', 'Отсутствие расчёта или ненулевой дрейф не означает нулевой дрейф.', clause)
                else:
                    semantic_checked += 1
            if has_drift and unavailable:
                if matches:
                    issue('drift_availability_mismatch', 'Один и тот же расчёт не может быть одновременно недоступным и числовым.', clause)
                elif whole_scope and not history_claim:
                    semantic_checked += 1  # unified не рассчитывает дрейф всей тренировки
                elif history_claim and not explicit and not sources:
                    # Нет пригодного исторического источника для этого утверждения.
                    # Не подменяем его наличием текущих сегментов.
                    semantic_checked += 1
                elif any(s[1] is not None for s in selected):
                    issue('drift_availability_mismatch', 'Для указанного сегмента дрейф рассчитан.', clause)
                elif not unknown:
                    semantic_checked += 1
                    if not history_claim:
                        unavailable_current += 1

            generic_limit = (not matches and not explicit and previous is None
                             and bool(re.search(r'не доказыва|не означает|не свидетельств', clause)))
            for declared, negated in signs:
                if generic_limit:
                    continue
                if value is not None:
                    if (_drift_sign(value) == declared) == negated:
                        issue('drift_direction_mismatch', 'Словесное направление противоречит знаку аэробного дрейфа.', clause)
                    else:
                        semantic_checked += 1
                        if not history_claim and not negated and matched is not None:
                            qualitative_current.add(matched[0])
                elif not negated:
                    # Следующее предложение может сообщить числовой результат.
                    # При отсутствии источника уже сейчас блокируем утверждение.
                    issue('drift_availability_mismatch', 'Направление дрейфа не подтверждено выбранным источником.', clause)
                if not matches and not generic_limit:
                    pending = (source_key, matched[0] if matched is not None else None, declared, negated)

            if value is not None and has_ef and (has_drift or previous is not None):
                for match in _DRIFT_EF_DIRECTION.finditer(clause):
                    word = match.group('direction')
                    if re.search(r'\bне\s*$', clause[:match.start('direction')]):
                        continue
                    observed = ('zero' if word.startswith('не измен') else
                                'negative' if word.startswith(('выше', 'увелич', 'повыс', 'вырос')) else 'positive')
                    if observed != _drift_sign(value):
                        issue('drift_ef_direction_mismatch', 'Изменение EF противоречит знаку аэробного дрейфа.', clause)
                    else:
                        semantic_checked += 1
                # В данном контракте нет процента изменения EF между половинами.
                if re.search(r'(?:\bef\b|эффективност\w*|отношени\w* мощности к чсс)[^;!?]{0,50}'
                             r'(?:выше|ниже|вырос\w*|увелич\w*|сниз\w*|повыс\w*|уменьш\w*)\s+на\s+'
                             + _NUMBER + r'\s*%', clause) and not history_claim:
                    issue('drift_ef_change_not_supported', 'Процент дрейфа нельзя выдавать за процент изменения EF внутри сегмента.', clause)
            if (matched is not None and matched[2] == 'partial'
                    and _DRIFT_QUALITY_OVERSTATEMENT.search(clause)
                    and not re.search(r'не (?:является|означает|позволяет|считается|доказывает)', clause)):
                issue('drift_quality_overstatement', 'Неполное покрытие не позволяет объявлять измерение полностью достоверным.', clause)
            if (has_ef and whole_scope and not scope_negated
                    and re.search(r'повыс\w*|повыш\w*|сниз\w*|сниж\w*|улучш\w*|ухудш\w*|увелич\w*|уменьш\w*|вырос\w*|упал\w*|выше|ниже', clause)
                    and (has_drift or previous is not None or re.search(r'половин\w*\s+тренировк', clause))):
                issue('drift_scope_mismatch', 'Изменение EF внутри сегмента нельзя переносить на половину всей тренировки.', clause)
            if has_drift or previous is not None:
                for match in _DRIFT_FITNESS_INFERENCE.finditer(clause):
                    if not _has_negation(clause, match.start()):
                        issue('unsupported_fitness_claim', 'Дрейф не доказывает изменение формы или выносливости.', clause)
    # Partial excerpts remain supported. Full reports must state every available
    # current drift; qualitative claims cannot replace a measured number.
    headings = [line.strip().lstrip('# ').replace('**', '').strip().rstrip(':')
                for line in text.splitlines() if _section_heading(line.strip())]
    full_report = (any(h.startswith('общая оценка') for h in headings)
                   and any(h.startswith('физиологическая реакция') for h in headings))
    required = qualitative_current | ({sid for sid, value, _ in current if value is not None} if full_report else set())
    for sid, value, _ in current:
        if sid in required and sid not in numeric_current:
            issue('drift_numeric_claim_missing', f'Укажи числовой аэробный дрейф сегмента {sid}: {value:g}%.', str(sid))
    if full_report and not any(value is not None for _, value, _ in current) and not unavailable_current:
        issue('drift_unavailability_explanation_missing',
              'Явно сообщи, что аэробный дрейф не рассчитан, и почему (нет пригодных сегментов или данные недостаточны).',
              'aerobic.segments')
    return numeric_checked, semantic_checked, len(numeric_current), unavailable_current


def _recovery_checkpoint_count(context: dict[str, Any]) -> int | None:
    summary = (context.get("intervals") or {}).get("summary") or {}
    value = summary.get("recovery_comparable_checkpoints")
    number = _number(value)
    if number is not None:
        return int(number)

    counts = []
    for path, child in _walk(context.get("intervals") or {}):
        if path and path[-1] == "comparable_checkpoints":
            number = _number(child)
            if number is not None:
                counts.append(int(number))
    return sum(counts) if counts else None


def _validate_recovery(
    text: str,
    context: dict[str, Any],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> int:
    count = _recovery_checkpoint_count(context)
    if count is None:
        if re.search(r"восстановлен", text):
            _add_issue(
                warnings,
                "recovery_not_verifiable",
                "В отчёте обсуждается восстановление, но число сопоставимых контрольных точек отсутствует в контексте.",
            )
        return 0

    if count == 0:
        patterns = (
            r"восстановлен\w*\s+(?:не было|отсутств\w*|не происходил\w*)",
            r"спортсмен\s+не\s+восстановил\w*",
            r"восстановлен\w*\s+отсутств\w*",
        )
        for pattern in patterns:
            for match in re.finditer(pattern, text):
                # The grammatical subject is a measurement/checkpoint, not recovery.
                before = text[max(0, match.start()-160):match.start()]
                before = re.split(r"[.!?;\n]", before)[-1]
                if re.search(r"(?:контрольн\w*\s+точ\w*|(?:пригодн\w*\s+)?данн\w*|измерени\w*|показател\w*)\s+(?:(?:для\s+)?(?:анализа|сравнения|оценки)\s+)?$", before):
                    continue
                after = text[match.end():match.end()+120]
                # Inverted sentence: «для анализа восстановления отсутствуют
                # подходящие сопоставимые контрольные точки».
                if re.search(r"(?:для\s+)?(?:анализа|оценки|сравнения)\b", before) and re.match(
                    r"\s+(?:(?:подходящ\w*|сопоставим\w*|пригодн\w*|необходим\w*)\s+)*(?:контрольн\w*\s+точ\w*|данн\w*|измерени\w*)\b", after):
                    continue
                _add_issue(
                    errors,
                    "recovery_absence_claim_without_measurement",
                    "Ноль сопоставимых контрольных точек означает отсутствие пригодного сравнения, а не отсутствие восстановления.",
                    evidence=match.group(0),
                )
                return 1
    return 0


def _target_total(context: dict[str, Any]) -> int | None:
    summary = (context.get("target") or {}).get("summary") or {}
    value = _number(summary.get("target_efforts_count"))
    return int(value) if value is not None else None


def _validate_target_counts(
    text: str,
    context: dict[str, Any],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> int:
    target = context.get("target") or {}
    total = _target_total(context)
    pattern = re.compile(
        r"(?P<done>\d+)\s*(?:из|/)\s*(?P<total>\d+)\s*"
        r"(?:целев\w+\s+)?(?:блок\w*|интервал\w*|усили\w*)",
        re.IGNORECASE,
    )
    checked = 0
    for match in pattern.finditer(text):
        nearby = text[max(0, match.start() - 100):match.end() + 40]
        if not re.search(r"выполн|исполн|соответств|распоз|сопостав", nearby):
            continue
        claimed_total = int(match.group("total"))
        claimed_done = int(match.group("done"))
        if claimed_done > claimed_total:
            _add_issue(
                errors,
                "target_count_impossible",
                "В отчёте число выполненных/сопоставленных усилий превышает общий размер выборки.",
                evidence=match.group(0),
            )
            checked += 1
        elif total is None:
            _add_issue(
                warnings,
                "target_count_not_verifiable",
                "В отчёте указано количество целевых усилий, но Python не передал общий счётчик.",
                evidence=match.group(0),
            )
        elif claimed_total != total:
            _add_issue(
                errors,
                "target_total_mismatch",
                f"В отчёте указано {claimed_total} целевых усилий, Python передал {total}.",
                evidence=match.group(0),
            )
            checked += 1
        else:
            checked += 1

    # Защита от смешения двух независимых групп счётчиков.
    execution = target.get("execution_quality") or {}
    matching = target.get("structural_matching") or {}
    if execution and matching and re.search(r"выполн|исполн", text) and re.search(r"распоз|соответств|сопостав", text):
        execution_total = sum(int(v) for v in execution.values() if _number(v) is not None)
        matching_total = sum(int(v) for v in matching.values() if _number(v) is not None)
        if execution_total and matching_total and execution_total != matching_total:
            _add_issue(
                warnings,
                "target_counter_groups_differ",
                "Счётчики качества выполнения и структурного соответствия различаются; в отчёте важно не объединять их в одну категорию.",
            )
    return checked


def _validate_completeness(
    text: str,
    context: dict[str, Any],
    errors: list[dict[str, Any]],
) -> int:
    stats = context.get("history_statistics") or {}
    completeness = context.get("completeness") or {}
    incomplete_history = (
        stats.get("history_coverage_complete") is False
        or (
            _number(stats.get("missing_fit_count")) is not None
            and int(stats["missing_fit_count"]) > 0
        )
    )
    partial_analysis = (context.get("status") or {}).get("status") == "partial"
    patterns = (
        r"\bполная\s+история\b",
        r"\bвсе\s+тренировки\s+за\s+последн",
        r"\bанализ\s+выполнен\s+полностью\b",
        r"\bданные\s+полностью\s+охватывают\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match and (incomplete_history or partial_analysis):
            _add_issue(
                errors,
                "completeness_overstated",
                "Отчёт заявляет полноту анализа, хотя Python пометил анализ/историческое покрытие как неполное.",
                evidence=match.group(0),
            )
            return 1
    return 0




def _validate_aerobic_absence_claim(
    text: str,
    context: dict[str, Any],
    errors: list[dict[str, Any]],
) -> int:
    aerobic = context.get("aerobic") or {}
    segments = aerobic.get("segments") or []
    unavailable = aerobic.get("status") == "no_aerobic_segments" or not segments
    if not unavailable:
        return 0

    patterns = (
        r"аэробн\w+\s+нагрузк\w*\s+(?:отсутств\w*|не было)",
        r"отсутстви\w+\s+аэробн\w+\s+нагрузк\w*",
        r"аэробн\w+\s+работ\w*\s+не было",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match and not _has_negation(text, match.start()):
            _add_issue(
                errors,
                "aerobic_load_absence_not_proven",
                "Отсутствие подходящих стабильных аэробных сегментов не доказывает отсутствие аэробной нагрузки в тренировке.",
                evidence=match.group(0),
            )
            return 1
    return 0


def _validate_null_backed_claims(
    text: str,
    context: dict[str, Any],
    warnings: list[dict[str, Any]],
) -> int:
    conditions = context.get("conditions") or {}
    temperature_missing = (
        conditions.get("average_temperature") is None
        and conditions.get("average_weather_temperature") is None
    )
    if temperature_missing:
        match = re.search(
            rf"(?:температур\w*|temperature)[^.\n]{{0,35}}?{_NUMBER}\s*°?\s*(?:c|с|градус\w*)",
            text,
            re.IGNORECASE,
        )
        if match:
            _add_issue(
                warnings,
                "temperature_not_available",
                "В отчёте приведена температура, но Python не передал измеренную температуру для этой тренировки.",
                evidence=match.group(0),
            )
            return 1
    return 0




# Исторические показатели имеют собственный источник, отличный от
# абсолютных показателей всей тренировки.
_HISTORY_MARKER = re.compile(r"аналог|сравнен|сравнива|сравнительн|истори|предыдущ\w*\s+(?:трен|занят)|прошл\w*\s+трен")
_DELTA_MARKER = re.compile(r"разниц|различ|минус|выше|ниже|больше|меньше|повыш|сниж|сниз|увелич|уменьш|вырос|упал|прирост")
_METRIC_LABEL = re.compile(r"мощност\w*|\bpower\b|\bчсс\b|пульс\w*|heart\s+rate|\bef\b|\bкпд\b|эффективност\w*|дрейф|\bdrift\b")
_METRIC_FIELDS = {
    "power": ("power_difference_watts", "average_power_difference_watts", "average_power_watts"),
    "heart_rate": ("heart_rate_difference_bpm", "average_heart_rate_difference_bpm", "average_heart_rate_bpm"),
    "efficiency": (None, "average_efficiency_change_percent", None),
    "drift": (None, "average_drift_difference_pp", None),
}
_UNITS = {
    "power": r"(?:вт|w)\b(?!\s*/)",
    "heart_rate": r"(?:уд(?:ар(?:а|ов)?)?\s*/\s*мин|bpm)\b",
    "efficiency": r"%",
    "drift": r"(?:п\.?\s*п\.?|процентн\w*\s+пункт\w*)",
}


def _metric_from_label(label):
    if re.search(r"мощност|power", label):
        return "power"
    if re.search(r"чсс|пульс|heart\s+rate", label):
        return "heart_rate"
    if re.search(r"дрейф|drift", label):
        return "drift"
    return "efficiency"


def _historical_rows(context):
    for section, key, kind in (
        ("intervals", "comparisons", "interval"),
        ("aerobic_history", "primary_comparisons", "aerobic"),
        ("aerobic_history", "supporting_comparisons", "aerobic"),
        ("structural", "similar_workouts", "structural"),
    ):
        for index, row in enumerate((context.get(section) or {}).get(key) or []):
            if isinstance(row, dict) and row.get("activity_id"):
                yield row, f"{section}.{key}.{index}", kind


_PROGRESSION_MARKER = re.compile(r'внутритренировочн\w*\s+сравнен|сравнен\w*\s+внутри\s+тренировк|\bprogression\b|within_workout_progression')


def _section_heading(line):
    if re.match(r'^#{1,6}\s+', line):
        return True
    # Bold section names, not every bold table label (e.g. "Конкретные
    # различия" must retain the preceding historical analogue).
    bold = re.fullmatch(r'\*\*([^*]+)\*\*\s*:?\s*', line)
    if not bold:
        return False
    label = bold.group(1).strip().rstrip(':')
    return bool(re.match(r'общая оценка|выполнение задания|физиологическая реакция|'
                         r'сравнение с историей|аэробное сравнение|интервальное сравнение|'
                         r'восстановление$|вывод тренера|ограничения$|'
                         r'внутритренировочное сравнение|сравнение внутри тренировки|историческ\w*\s+(?:аэробн\w*\s+)?сравнени', label)
                or _PROGRESSION_MARKER.search(label))


def _progression_ids(line, context):
    ids = []
    clean = line.replace('`', '').replace('\\_', '_')
    raw_ids = set(re.findall(r'\b(?:aerobic|seg|segment)[_-][a-z0-9_-]+\b', clean)) - {'segment_id'}
    for seg in (context.get('aerobic') or {}).get('segments') or []:
        sid = seg.get('segment_id')
        if sid and re.search(r'(?<!\w)' + re.escape(str(sid).lower()) + r'(?!\w)', clean):
            ids.append(sid)
    if raw_ids - {str(sid).lower() for sid in ids}:
        return ()  # unknown explicit segment: do not inherit an older pair
    return tuple(ids) if ids else None


def _progression_orientation(line, ids):
    """Explicit `later_id минус baseline_id` must preserve the direction."""
    if len(ids) != 2:
        return None
    clean = line.replace('`', '').replace('**', '').replace('\\_', '_')
    for first, second in (ids, ids[::-1]):
        if re.search(r'(?<!\w)' + re.escape(str(first).lower()) + r'\s+минус\s+'
                     + re.escape(str(second).lower()) + r'(?!\w)', clean):
            return (first, second)
    return None


def _report_lines(text, context):
    """Сохраняет область раздела и однозначно названный исторический аналог.

    Не подставляет первый аналог при отсутствии даты/идентификатора.
    Не переносит аналог через заголовок другого раздела.
    """
    rows = list(_historical_rows(context))
    raw_date = (context.get("workout") or {}).get("start_date")
    year = None
    if isinstance(raw_date, str):
        try:
            year = date.fromisoformat(raw_date[:10]).year
        except ValueError:
            pass
    section_history = False
    selected = None
    delta_table = False
    progression = False
    progression_ids = ()
    progression_orientation = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = _section_heading(line)
        clean_start = line.lstrip('#* -').strip()
        if _PROGRESSION_MARKER.match(clean_start) or (heading and _PROGRESSION_MARKER.search(line)):
            progression = True
            section_history = False
            progression_ids = ()
            progression_orientation = None
            selected = None
            delta_table = False
        elif heading or (progression and re.match(r'^(?:\d+\.\s*)?(?:аналог|историческ\w*\s+аналог|сравнение с историей)\b', clean_start)):
            progression = False
            progression_ids = ()
            progression_orientation = None
            selected = None
            delta_table = False
        if progression:
            ids = _progression_ids(line, context)
            if ids is not None:
                if ids != progression_ids:
                    progression_orientation = None
                progression_ids = ids
                orientation = _progression_orientation(line, ids)
                if orientation is not None:
                    progression_orientation = orientation
            if "|" not in line and re.search(r"различия|разницы|минус", line):
                delta_table = True
            # Distinct source key, never a historical activity ID.
            yield line, True, ('progression', progression_ids, progression_orientation), delta_table
            continue
        if heading:
            section_history = bool(_HISTORY_MARKER.search(line))
            selected = None
            delta_table = False
        history = section_history or bool(_HISTORY_MARKER.search(line))
        # Явная новая карточка аналога без даты не наследует старую.
        if history and re.search(r"(?:наиболее качественн\w*|второй|первый|следующ\w*|другой)\s+(?:по качеству\s+)?аналог", line):
            selected = None
            delta_table = False
        dates = {d.isoformat() for d, _ in _extract_report_dates(line, year)}
        if history and dates:
            candidates = {row["activity_id"] for row, _, _ in rows
                          if str(row.get("start_date") or "")[:10] in dates}
            # Если дата общая для нескольких активностей, точное имя/ID может уточнить выбор.
            if len(dates) == 1 and len(candidates) > 1:
                by_name = {row["activity_id"] for row, _, _ in rows
                           if row["activity_id"] in candidates and any(
                               isinstance(v, str) and v and v.lower() in line
                               for v in (row.get("activity_id"), row.get("activity_name")))}
                if by_name:
                    candidates = by_name
            selected = next(iter(candidates)) if len(dates) == 1 and len(candidates) == 1 else None
        elif history and not dates and re.search(r"аналог|тренировка:", line):
            named = {row["activity_id"] for row, _, _ in rows if any(
                isinstance(v, str) and v and v.lower() in line
                for v in (row.get("activity_id"), row.get("activity_name")))}
            if len(named) == 1:
                selected = next(iter(named))
            elif len(named) > 1:
                selected = None
        if history and "|" not in line and re.search(r"(?:конкретн\w*\s+)?различия|разницы|текущая тренировка минус", line):
            delta_table = True
        yield line, history, selected if history else None, delta_table if history else False


def _absolute_metric_text(text, context):
    """Не сравнивает разницы, значения отдельных сегментов или целевые
    усилия с абсолютной мощностью всей тренировки."""
    result = []
    for line, history, _, _ in _report_lines(text, context):
        if history or _DELTA_MARKER.search(line) or "|" in line:
            continue
        if re.search(r"(?:сегмент|интервал|усилие|блок|полoвин|половин)\w*", line) and not re.search(r"за всю тренировку|всей тренировк|за тренировку", line):
            continue
        result.append(line)
    return "\n".join(result)


def _statistic(text):
    """Определяет статистику, явно названную в историческом утверждении."""
    has_minimum = bool(
        re.search(r"минимальн\w*|наименьш\w*|\bminimum\b|\bmin\b", text)
    )
    has_maximum = bool(
        re.search(r"максимальн\w*|наибольш\w*|\bmaximum\b|\bmax\b", text)
    )
    # Если локальный фрагмент содержит оба экстремума, нельзя приписывать
    # первое встретившееся значение одному из них без отдельной привязки.
    if has_minimum and has_maximum:
        return None
    if has_minimum:
        return "minimum"
    if has_maximum:
        return "maximum"
    if re.search(r"медиан|\bmedian\b", text):
        return "median"
    if re.search(r"средн\w*\s+(?:разниц|различ)|(?:разниц|различ)\w*[^\n]{0,20}средн|\bmean\b|\bв среднем\b", text):
        return "mean"
    return None


def _sources_for_difference(context, activity_id, metric, statistic, pair_ids):
    if not activity_id:
        return []
    if isinstance(activity_id, tuple) and activity_id[0] == 'progression':
        ids, orientation = activity_id[1:]
        if len(ids) != 2 or statistic not in (None, 'mean') or pair_ids:
            return []
        progression = (context.get('aerobic_history') or {}).get('within_workout_progression') or {}
        field = {'power': 'average_power_watts', 'heart_rate': 'heart_rate_bpm',
                 'efficiency': 'efficiency_change_percent', 'drift': 'drift_difference_pp'}[metric]
        result = []
        for index, row in enumerate(progression.get('comparisons') or []):
            ref, cand = row.get('reference') or {}, row.get('candidate') or {}
            pair = (ref.get('segment_id'), cand.get('segment_id'))
            if set(pair) != set(ids) or (orientation is not None and orientation != pair):
                continue
            if metric in ('heart_rate', 'efficiency', 'drift') and (row.get('quality') or {}).get('heart_rate_comparable') is not True:
                continue
            if metric == 'drift' and row.get('drift_comparable') is not True:
                continue
            value = _number((row.get('differences') or {}).get(field))
            if value is not None:
                result.append((value, f'aerobic_history.within_workout_progression.comparisons.{index}.differences.{field}'))
        return result
    interval_field, aerobic_field, pair_field = _METRIC_FIELDS[metric]
    result = []
    for row, path, kind in _historical_rows(context):
        if row.get("activity_id") != activity_id:
            continue
        if pair_ids:
            if kind != "interval" or pair_field is None or statistic is not None:
                continue
            for index, pair in enumerate(row.get("pair_examples") or []):
                ids = {str(pair.get("reference_effort_id")), str(pair.get("candidate_effort_id"))}
                if len(pair_ids) == 2:
                    if tuple(pair_ids) != (str(pair.get("reference_effort_id")), str(pair.get("candidate_effort_id"))):
                        continue
                elif len(pair_ids) != 1 or pair_ids[0] not in ids:
                    continue
                if metric == "heart_rate" and (pair.get("quality") or {}).get("heart_rate_comparable") is not True:
                    continue
                value = _number((pair.get("differences") or {}).get(pair_field))
                if value is not None:
                    result.append((value, f"{path}.pair_examples.{index}.differences.{pair_field}"))
        elif kind == "interval" and interval_field and statistic:
            stats = (row.get("summary") or {}).get(interval_field)
            if isinstance(stats, dict):
                value = _number(stats.get(statistic))
                if value is not None:
                    result.append((value, f"{path}.summary.{interval_field}.{statistic}"))
        elif kind == "aerobic" and statistic in (None, "mean"):
            value = _number(row.get(aerobic_field))
            if value is not None:
                result.append((value, f"{path}.{aerobic_field}"))
    return result


_COUNT_WORDS = {
    "один": 1, "одна": 1, "одного": 1, "одну": 1,
    "два": 2, "две": 2, "двух": 2, "двумя": 2,
    "три": 3, "трех": 3, "трёх": 3, "тремя": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4, "четырьмя": 4,
    "пять": 5, "пяти": 5, "пятью": 5,
    "шесть": 6, "шести": 6, "шестью": 6,
    "семь": 7, "семи": 7, "семью": 7,
    "восемь": 8, "восьми": 8, "восемью": 8,
    "девять": 9, "девяти": 9,
    "десять": 10, "десяти": 10,
}


def _parse_report_count(raw):
    if raw.isdigit():
        return int(raw)
    normalized = raw.lower().replace("ё", "е")
    return _COUNT_WORDS.get(normalized)


def _validate_historical_sample_scope(text, context, errors, warnings):
    """Проверяет явно названные счётчики отдельно от размера выборки."""
    checked = 0
    count = r"(?P<count>\d+|" + "|".join(
        sorted(_COUNT_WORDS, key=len, reverse=True)
    ) + r")"
    units = r"(?:сопоставленн\w*\s+)?(?:пар\w*|усили[йяюеямх]*|сегмент\w*)\b"
    direct = re.compile(
        r"\b(?P<verb>проанализировано|проанализировал[аи]?|сопоставлено|сопоставил[аи]?)\s+"
        + count + r"\s+" + units
    )
    basis = re.compile(
        r"(?:на\s+основе|на\s+основании|по\s+результатам|исходя\s+из)\s+"
        + count + r"\s+(?:показанн\w*\s+)?(?:пример\w*|" + units + r")"
    )
    scoped_lines = []
    for line, history, activity_id, delta in _report_lines(text, context):
        if not history or isinstance(activity_id, tuple):
            continue
        # Multiple explicitly dated counts on one line must not inherit one ID.
        if len(_extract_report_dates(line, None)) > 1:
            parts = re.split(r'\s+и\s+(?=\d+\s+(?:пар|сегмент|усили))|;\s*', line)
            if len(parts) > 1:
                for part in parts:
                    dates = {d.isoformat() for d, _ in _extract_report_dates(part, None)}
                    ids = {row['activity_id'] for row, _, kind in _historical_rows(context)
                           if kind == 'interval' and str(row.get('start_date') or '')[:10] in dates}
                    scoped_lines.append((part, next(iter(ids)) if len(ids) == 1 else None))
                continue
        scoped_lines.append((line, activity_id))
    matched_count = re.compile(count + r'\s+(?:сопоставленн\w*\s+)?(?:пар\w*|усили[йяюеямх]*|сегмент\w*)\b(?=[^\n;]{0,90}(?:тренировк|аналог|\d{4}-\d{2}-\d{2}))')
    hr_count = re.compile(r'(?:по|для|из)\s+' + count + r'\s+пар\w*\s+с\s+сопоставим\w*\s+чсс')
    for line, activity_id in scoped_lines:
        clean = line.replace("**", "").replace("`", "")
        claims = [(m, "analyzed_pairs_count" if m.group("verb").startswith("проанализ")
                   else "matched_pairs_count") for m in direct.finditer(clean)]
        claims += [(m, "analyzed_pairs_count") for m in basis.finditer(clean)]
        claims += [(m, "heart_rate_comparable_pairs") for m in hr_count.finditer(clean)]
        for field, label in (
            ('matched_pairs_count', r'сопоставленн\w*\s+(?:пар\w*|усили[йяюеямх]*|сегмент\w*)|matched_pairs_count'),
            ('analyzed_pairs_count', r'проанализированн\w*\s+(?:пар\w*|усили[йяюеямх]*)|analyzed_pairs_count'),
            ('heart_rate_comparable_pairs', r'пар\w*\s+с\s+сопоставим\w*\s+чсс|heart_rate_comparable_pairs'),
        ):
            claims += [(m, field) for m in re.finditer(r'(?:' + label + r')\s*[:=]\s*' + count + r'\b', clean)]
        if not claims and re.search(r'сопоставим|сопоставлен|обнаружено|^\d+\s+', clean):
            claims += [(m, "matched_pairs_count") for m in matched_count.finditer(clean)]
        for match, field in claims:
            reported = _parse_report_count(match.group("count"))
            if field == 'matched_pairs_count' and re.search(r'\s+(?:с|по)\s+(?:сопоставим\w*\s+)?чсс\b', clean[match.end():match.end()+45]):
                field = 'heart_rate_comparable_pairs'
            rows = [(row, path) for row, path, kind in _historical_rows(context)
                    if activity_id and row.get("activity_id") == activity_id and kind == "interval"]
            if field == 'matched_pairs_count' and not rows and activity_id and any(r['activity_id'] == activity_id and k == 'aerobic' for r, _, k in _historical_rows(context)) and match.re is not direct:
                continue
            if _has_negation(clean, match.start()) or len(rows) != 1 or reported is None:
                _add_issue(warnings, "historical_sample_scope_not_verifiable",
                           "Не удалось однозначно определить утверждение или интервальный аналог.", evidence=line)
                continue
            row, path = rows[0]
            if field == 'heart_rate_comparable_pairs':
                expected = _number((row.get('summary') or {}).get(field))
                source = f"{path}.summary.{field}"
            else:
                expected = _number(row.get(field))
                source = f"{path}.{field}"
            if expected is None or expected < 0 or not expected.is_integer():
                _add_issue(warnings, "historical_sample_scope_not_verifiable",
                           "Не передан соответствующий счётчик Python.", evidence=line, source=source)
                continue
            checked += 1
            if reported != expected:
                _add_issue(errors, "historical_sample_scope_mismatch",
                           f"Указано {reported}, Python: {field}={int(expected)}. "
                           f"Число переданных примеров: {len(row.get('pair_examples') or [])}.",
                           evidence=line, source=source)
    return checked


def _difference_value_matches(raw, actual, expected):
    # Допуск соответствует точности, с которой число приведено в отчёте.
    decimals = len(raw.replace(",", ".").partition(".")[2])
    tolerance = 0.5 * 10 ** (-decimals) + 1e-8
    return abs(actual - expected) <= tolerance


def _check_difference(context, activity_id, metric, raw, value, statistic, pair_ids, evidence, errors, warnings):
    sources = _sources_for_difference(context, activity_id, metric, statistic, pair_ids)
    if len(sources) != 1:
        message = ("Не удалось однозначно установить пару сегментов, пригодность измерения или поле progression. Требуется ручная проверка."
                   if isinstance(activity_id, tuple) else
                   "Не удалось однозначно установить аналог, тип статистики или источник разницы. Требуется ручная проверка.")
        _add_issue(warnings, f"{metric}_difference_not_verifiable",
                   message,
                   evidence=evidence)
        return 0
    expected, path = sources[0]
    if not _difference_value_matches(raw, value, expected):
        sign_mismatch = value * expected < 0 and _difference_value_matches(raw, abs(value), abs(expected))
        # Отдельный код сохраняет существующую регрессию проверки знаков.
        code = f"{metric}_difference_sign_mismatch" if sign_mismatch else f"{metric}_difference_value_mismatch"
        _add_issue(errors, code,
                   f"Разница {value:g} не соответствует Python: {expected:g} ({path}).",
                   evidence=evidence, source=path)
    return 1


def _ordered_historical_comparison(line, context, errors, warnings):
    """Handle explicit ordered date list + two values per statistic.

    Return None for other syntax; ambiguous dates/values remain blocking warnings.
    Short dates resolve only to a unique historical activity in workout year.
    """
    if not re.search(r"\bvs\b", line) or "соответственно" not in line:
        return None
    date_list = re.search(r"\((\d{1,2}\.\d{1,2}(?:\.\d{4})?|\d{4}-\d{2}-\d{2})\s*(?:и|,)\s*(\d{1,2}\.\d{1,2}(?:\.\d{4})?|\d{4}-\d{2}-\d{2})\)", line)
    if not date_list:
        return None
    year = str((context.get('workout') or {}).get('start_date') or '')[:4]
    activities = []
    for raw in date_list.groups():
        try:
            if '-' in raw:
                day = date.fromisoformat(raw).isoformat()
            else:
                parts = raw.split('.')
                day = date(int(parts[2] if len(parts) == 3 else year), int(parts[1]), int(parts[0])).isoformat()
        except (ValueError, IndexError):
            return None
        matches = {r['activity_id'] for r, _, kind in _historical_rows(context)
                   if kind in ('interval', 'aerobic') and str(r.get('start_date') or '')[:10] == day}
        activities.append(next(iter(matches)) if len(matches) == 1 else None)
    if None in activities or len(set(activities)) != 2:
        return None
    # Require explicit statistic and both units. Do not silently drop extra metrics.
    tail = line[date_list.end():]
    anchors = list(_METRIC_LABEL.finditer(tail))
    claims = []
    for i, anchor in enumerate(anchors):
        metric = _metric_from_label(anchor.group())
        suffix = tail[anchor.end():anchors[i+1].start() if i+1 < len(anchors) else len(tail)]
        stat = _statistic(suffix.split(')', 1)[0])
        unit = _UNITS[metric]
        pair = re.search(r'(?P<a>' + _NUMBER + r')\s*' + unit + r'\s+vs\s+(?P<b>' + _NUMBER + r')\s*' + unit, suffix)
        if pair and stat:
            claims.append((metric, stat, pair.group('a'), pair.group('b')))
        elif re.search(_NUMBER + r'\s*' + unit, suffix):
            return None
    if not claims or len(claims) != len(re.findall(r'\bvs\b', tail)) or len(re.findall(_NUMBER, tail)) != 2 * len(claims):
        return None
    checked = 0
    for metric, stat, a, b in claims:
        for activity, raw in zip(activities, (a, b)):
            checked += _check_difference(context, activity, metric, raw, _parse_number(raw), stat, [], line, errors, warnings)
    return checked


def _validate_difference_signs(text, context, errors, warnings):
    """Сверяет разницы только с однозначным аналогом и конкретным полем.

    Поддерживает Markdown-таблицы, mean/median/min/max, направленные
    фразы и явно названные пары усилий. Не угадывает источник.
    """
    checked = 0
    progression_checked = 0
    def check(*args):
        nonlocal progression_checked
        count = _check_difference(*args)
        if isinstance(args[1], tuple):
            progression_checked += count
            return 0
        return count

    active_pair = []
    pair_activity = None
    pair_indent = None
    # _report_lines strips indentation; a pair card is scoped by its explicit
    # header and reset by a new heading, analogy, aggregate or comparison card.
    raw_lines = (raw for raw in text.splitlines() if raw.strip())
    for (line, history, activity_id, delta_table), raw_line in zip(_report_lines(text, context), raw_lines):
        indent = len(raw_line) - len(raw_line.lstrip())
        if not history or _section_heading(line) or activity_id != pair_activity:
            active_pair = []
            pair_indent = None
            pair_activity = activity_id
        elif active_pair and pair_indent is not None and indent <= pair_indent:
            active_pair = []
            pair_indent = None
        if not history:
            continue
        clean = line.replace("**", "").replace("`", "").replace("\\_", "_")
        ordered = (_ordered_historical_comparison(clean, context, errors, warnings)
                   if not isinstance(activity_id, tuple) and _HISTORY_MARKER.search(clean) else None)
        if ordered is not None:
            checked += ordered
            active_pair = []
            continue
        pair_ids = re.findall(r"\b(?:[a-z0-9]+_)*effort_\d+\b", clean)
        if pair_ids and re.search(r'\bvs\b', clean) and len(pair_ids) != 2:
            pair_ids = ['__invalid_pair__']
        if pair_ids:
            active_pair = pair_ids if len(pair_ids) == 2 and activity_id and not isinstance(activity_id, tuple) else []
            pair_indent = indent if re.match(r'^\s*(?:[-*+]\s+|\d+\.\s+)', raw_line) else None
        elif re.search(r'^(?:[\s*+-]*)(?:сравнение|аналог|тренировка|дата|агрегат|сводка|общие выводы|всего|примеры сравнений)', clean):
            active_pair = []
        elif active_pair and re.search(r'^(?:[\s*+-]*)(?:различия|разница|средняя мощность|средняя чсс|мощность|чсс)\b', clean):
            pair_ids = active_pair
        elif active_pair and not re.search(r'^(?:[\s*+-]*)(?:качество|примечание|ограничения)\b', clean):
            active_pair = []
        if "|" in clean:
            cells = [c.strip() for c in clean.strip("|").split("|")]
            if len(cells) < 2:
                continue
            label = cells[0]
            match = _METRIC_LABEL.search(label)
            if not match or re.search(r"предыдущ|предшеств|базов|максимальн", label):
                continue
            metric = _metric_from_label(match.group())
            value_cell = cells[1]
            if metric == "drift" and re.search(_NUMBER + r"\s*%", value_cell):
                # Абсолютный дрейф сегмента (или ошибочная единица разницы)
                # проверяется в _validate_drift, а не как историческая разница.
                continue
            number = re.search(_NUMBER, value_cell)
            if not number:
                continue
            raw = number.group()
            statistic = _statistic(value_cell) or _statistic(label)
            if not (delta_table or _DELTA_MARKER.search(label) or raw.startswith(("+", "-"))):
                _add_issue(warnings, f"{metric}_historical_value_scope_ambiguous",
                           "Неясно, является ли значение абсолютным показателем или разницей.", evidence=line)
                continue
            checked += check(context, activity_id, metric, raw, _parse_number(raw), statistic, pair_ids, line, errors, warnings)
            if len(cells) > 2:
                for bound in re.finditer(r"(?P<label>мин(?:imum)?|макс(?:imum)?|min|max)\s*[:=]\s*(?P<value>" + _NUMBER + r")", cells[2]):
                    stat = "minimum" if bound.group("label").startswith(("мин", "min")) else "maximum"
                    raw_bound = bound.group("value")
                    checked += check(context, activity_id, metric, raw_bound, _parse_number(raw_bound), stat, pair_ids, line, errors, warnings)
            continue

        # «Дрейф эффективности» — единый показатель, не процент изменения EF.
        clean = re.sub(r"дрейф\w*\s+эффективност\w*", "дрейф", clean)
        if pair_ids:
            for date_pattern in _DATE_PATTERNS:
                clean = date_pattern.sub(" ", clean)
        clean = re.sub(r"\bкпд\s*\(\s*ef\s*\)|\bef\s*\(\s*кпд\s*\)", "ef", clean)
        anchors = list(_METRIC_LABEL.finditer(clean))
        for index, anchor in enumerate(anchors):
            metric = _metric_from_label(anchor.group())
            end = anchors[index + 1].start() if index + 1 < len(anchors) else len(clean)
            suffix = clean[anchor.end():end]
            prefix = clean[max(0, anchor.start() - 45):anchor.start()]
            # Не используем направление предыдущего показателя после запятой.
            prefix = re.split(r"[,;.!?]\s+|\s+и\s+", prefix)[-1]
            prefix = re.sub(r"\bот\s+\d{1,4}[-./]\d{1,2}[-./]\d{2,4}\b", "", prefix)
            match = re.search(r"(?P<value>" + _NUMBER + r")\s*" + _UNITS[metric], suffix)
            if not match:
                continue
            raw = match.group("value")
            before = suffix[:match.start()]
            after = suffix[match.end():match.end() + 30]
            nearby = prefix + anchor.group() + before + after
            if not (_DELTA_MARKER.search(nearby) or (metric == "efficiency" and re.search(r"изменени", nearby)) or raw.startswith(("+", "-"))):
                _add_issue(warnings, f"{metric}_historical_value_scope_ambiguous",
                           "Историческое числовое утверждение не привязано к однозначному типу показателя.", evidence=line)
                continue
            # Диапазоны, смешанные утверждения, базовый пульс и проценты FTP
            # нельзя трактовать как единичную разницу средней мощности/ЧСС.
            if re.search(r"базов|предыдущ\w*\s+нагруз|предшеств|восстановлен|диапазон|\bот\s+[-+]?\d|\d\s*-\s*\d|\bдо\s+[-+]?\d", nearby):
                _add_issue(warnings, f"{metric}_difference_not_verifiable", "Сложное сравнительное утверждение требует отдельной проверки.", evidence=line)
                continue
            value = _parse_number(raw)
            direction = prefix + " " + before + " " + after
            negative = bool(re.search(r"ниже|меньше|сниж|сниз|уменьш|упал", direction))
            positive = bool(re.search(r"выше|больше|повыш|увелич|вырос|прирост", direction))
            if negative and positive:
                _add_issue(warnings, f"{metric}_difference_direction_ambiguous", "В одной фразе несколько направлений изменения.", evidence=line)
                continue
            if pair_ids and ((negative and raw.startswith('+')) or (positive and raw.startswith('-'))):
                _add_issue(errors, f"{metric}_difference_sign_mismatch", "Знак числа противоречит направлению изменения в паре усилий.", evidence=line)
                continue
            if not raw.startswith(("+", "-")):
                if negative:
                    value = -abs(value)
                elif positive:
                    value = abs(value)
            statistic = _statistic(prefix + anchor.group() + before + re.split(r'\s*\(?(?:медиан|median|минимальн|максимальн)\w*\s', after, maxsplit=1)[0])
            if pair_ids and not re.search(r'медиан|минимальн|максимальн|\bmean\b|\bmedian\b|по всем|в среднем|средн\w*\s+(?:разниц|различ)', prefix + anchor.group() + before + after):
                statistic = None
            elif not pair_ids and statistic is None and re.search(r"среднее\s+(?:различие|разница)", prefix):
                statistic = "mean"
            checked += check(context, activity_id, metric, raw, value, statistic, pair_ids, line, errors, warnings)
            if not pair_ids and not isinstance(activity_id, tuple):
                extra_pattern = r'\(\s*(?P<stat>медиан\w*|median|минимальн\w*|максимальн\w*)\s*[:=]?\s*(?P<value>' + _NUMBER + r')\s*' + _UNITS[metric] + r'\s*\)'
                for extra in re.finditer(extra_pattern, suffix[match.end():]):
                    extra_stat = _statistic(extra.group('stat'))
                    if extra_stat:
                        extra_raw = extra.group('value')
                        checked += check(context, activity_id, metric, extra_raw, _parse_number(extra_raw), extra_stat, [], line, errors, warnings)
    return checked, progression_checked


def validate_workout_report(report: str, context: dict[str, Any]) -> dict[str, Any]:
    """
    Проверяет текст отчёта Gemma по компактному контексту Python.

    `validation_failed` — найдено противоречие.
    `validation_warning` — часть утверждений нельзя проверить.
    `validated` — проверяемые утверждения не противоречат контексту.
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if not isinstance(report, str) or not report.strip():
        _add_issue(
            errors,
            "empty_report",
            "Отчёт должен быть непустой строкой.",
        )
        return {
            "status": VALIDATION_FAILED,
            "checks": {},
            "errors": errors,
            "warnings": warnings,
            "summary": {"errors_count": 1, "warnings_count": 0},
        }

    if not isinstance(context, dict):
        _add_issue(
            errors,
            "invalid_context",
            "Контекст Python должен быть словарём.",
        )
        return {
            "status": VALIDATION_FAILED,
            "checks": {},
            "errors": errors,
            "warnings": warnings,
            "summary": {"errors_count": 1, "warnings_count": 0},
        }

    text = _normalized_text(report)

    checks: dict[str, int] = {}

    checks["ftp_numeric_claims"], checks["ftp_average_power_percent_claims"] = _validate_ftp(
        text, context, errors, warnings
    )

    absolute_text = _absolute_metric_text(text, context)

    checks["average_power_numeric_claims"] = _validate_labeled_number(
        absolute_text, context,
        pattern=re.compile(rf"(?:средн\w*\s+мощност\w*|average\s+power)[^.\n]{{0,35}}?(?P<value>{_NUMBER})\s*(?:вт|w)\b", re.IGNORECASE),
        field_names={"average_power"},
        label="average_power",
        errors=errors,
        warnings=warnings,
        absolute_tolerance=1.5,
        path_contains_any={"load_profile"},
    )

    checks["heart_rate_numeric_claims"] = _validate_labeled_number(
        absolute_text, context,
        pattern=re.compile(rf"(?:средн\w*\s+(?:чсс|пульс\w*)|average\s+heart\s+rate)[^.\n]{{0,35}}?(?P<value>{_NUMBER})\s*(?:уд/?мин|bpm)\b", re.IGNORECASE),
        field_names={"average_heart_rate", "average_paired_heart_rate", "paired_heart_rate"},
        label="heart_rate",
        errors=errors,
        warnings=warnings,
        absolute_tolerance=2.0,
        path_contains_any={"load_profile"},
    )

    (checks["drift_numeric_claims"], checks["drift_semantic_claims"],
     checks["drift_current_numeric_segments"], checks["drift_current_unavailability_claims"]) = _validate_drift(
        text, context, errors, warnings
    )

    (checks["historical_difference_signs"], checks["within_workout_difference_claims"]) = _validate_difference_signs(
        text, context, errors, warnings
    )

    checks["historical_sample_scope"] = _validate_historical_sample_scope(
        text, context, errors, warnings
    )

    checks["historical_dates"] = _validate_historical_dates(
        text, context, errors, warnings
    )

    checks["unsupported_fitness_claims"] = _validate_unsupported_fitness_claims(
        text, context, errors
    )

    checks["recovery_claims"] = _validate_recovery(
        text, context, errors, warnings
    )

    checks["target_count_claims"] = _validate_target_counts(
        text, context, errors, warnings
    )

    checks["completeness_claims"] = _validate_completeness(
        text, context, errors
    )

    checks["null_backed_claims"] = _validate_null_backed_claims(
        text, context, warnings
    )

    checks["aerobic_absence_claims"] = _validate_aerobic_absence_claim(
        text, context, errors
    )

    if not errors and not warnings and not any(checks.values()):
        _add_issue(warnings, "no_verifiable_claims", "Не обнаружено проверяемых утверждений; отчёт требует ручной проверки.")

    if errors:
        status = VALIDATION_FAILED
    elif warnings:
        status = VALIDATION_WARNING
    else:
        status = VALIDATED

    return {
        "status": status,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "errors_count": len(errors),
            "warnings_count": len(warnings),
            "checks_with_claims_count": sum(value > 0 for value in checks.values()),
            "fitness_change": context.get("fitness_change"),
        },
    }