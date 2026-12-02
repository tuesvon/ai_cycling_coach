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
    if not re.search(r"сравнен|истори|аналог|прошл(?:ой|ую|ых)\s+трен", text):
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
    if not report_dates:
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


def _validate_drift(
    text: str,
    context: dict[str, Any],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> int:
    drift_values = _numeric_values(context, {"drift_percent"})
    pattern = re.compile(
        rf"(?:дрейф|drift)[^.\n]{{0,45}}?(?P<value>{_NUMBER})\s*%",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(text))
    checked = 0

    for match in matches:
        value = _parse_number(match.group("value"))
        if not drift_values:
            _add_issue(
                warnings,
                "drift_not_verifiable",
                "В отчёте указан дрейф, но в контексте нет рассчитанного значения дрейфа.",
                evidence=match.group(0),
            )
            continue
        checked += 1
        if not any(_close(value, expected, absolute=0.15, relative=0.01) for expected, _ in drift_values):
            _add_issue(
                errors,
                "drift_value_mismatch",
                "Значение дрейфа в отчёте не совпадает ни с одним рассчитанным Python сегментом.",
                evidence=match.group(0),
            )

    # Отдельно проверяем словесное направление, если отчёт связывает его с числом.
    for match in re.finditer(r"(отрицательн\w+|положительн\w+)\s+(?:аэробн\w+\s+)?дрейф", text):
        word = match.group(1)
        nearby = text[max(0, match.start() - 70):match.end() + 70]
        numeric_match = re.search(_NUMBER + r"\s*%", nearby)
        if not numeric_match:
            continue
        reported = _parse_number(numeric_match.group(0).rstrip("%").strip())
        expected_negative = word.startswith("отрицательн")
        if (reported < 0) != expected_negative and reported != 0:
            _add_issue(
                errors,
                "drift_direction_mismatch",
                "Словесное направление дрейфа противоречит знаку указанного значения.",
                evidence=match.group(0) + " / " + numeric_match.group(0),
            )
    return checked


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
            match = re.search(pattern, text)
            if match:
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
_METRIC_LABEL = re.compile(r"мощност\w*|\bpower\b|\bчсс\b|пульс\w*|heart\s+rate|\bef\b|эффективност\w*|дрейф|\bdrift\b")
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
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = bool(re.match(r"^#{1,6}\s+", line))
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
                if not set(pair_ids).issubset(ids):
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
    for line, history, activity_id, _ in _report_lines(text, context):
        if not history:
            continue
        clean = line.replace("**", "").replace("`", "")
        claims = [(m, "analyzed_pairs_count" if m.group("verb").startswith("проанализ")
                   else "matched_pairs_count") for m in direct.finditer(clean)]
        claims += [(m, "analyzed_pairs_count") for m in basis.finditer(clean)]
        for match, field in claims:
            reported = _parse_report_count(match.group("count"))
            rows = [(row, path) for row, path, kind in _historical_rows(context)
                    if activity_id and row.get("activity_id") == activity_id and kind == "interval"]
            if _has_negation(clean, match.start()) or len(rows) != 1 or reported is None:
                _add_issue(warnings, "historical_sample_scope_not_verifiable",
                           "Не удалось однозначно определить утверждение или интервальный аналог.", evidence=line)
                continue
            row, path = rows[0]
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
        _add_issue(warnings, f"{metric}_difference_not_verifiable",
                   "Не удалось однозначно установить аналог, тип статистики или источник разницы. Требуется ручная проверка.",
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


def _validate_difference_signs(text, context, errors, warnings):
    """Сверяет разницы только с однозначным аналогом и конкретным полем.

    Поддерживает Markdown-таблицы, mean/median/min/max, направленные
    фразы и явно названные пары усилий. Не угадывает источник.
    """
    checked = 0
    for line, history, activity_id, delta_table in _report_lines(text, context):
        if not history:
            continue
        clean = line.replace("**", "").replace("`", "").replace("\\_", "_")
        pair_ids = re.findall(r"\beffort_\d+\b", clean)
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
            number = re.search(_NUMBER, value_cell)
            if not number:
                continue
            raw = number.group()
            statistic = _statistic(value_cell) or _statistic(label)
            if not (delta_table or _DELTA_MARKER.search(label) or raw.startswith(("+", "-"))):
                _add_issue(warnings, f"{metric}_historical_value_scope_ambiguous",
                           "Неясно, является ли значение абсолютным показателем или разницей.", evidence=line)
                continue
            checked += _check_difference(context, activity_id, metric, raw, _parse_number(raw), statistic, pair_ids, line, errors, warnings)
            if len(cells) > 2:
                for bound in re.finditer(r"(?P<label>мин(?:imum)?|макс(?:imum)?|min|max)\s*[:=]\s*(?P<value>" + _NUMBER + r")", cells[2]):
                    stat = "minimum" if bound.group("label").startswith(("мин", "min")) else "maximum"
                    raw_bound = bound.group("value")
                    checked += _check_difference(context, activity_id, metric, raw_bound, _parse_number(raw_bound), stat, pair_ids, line, errors, warnings)
            continue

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
            if not (_DELTA_MARKER.search(nearby) or raw.startswith(("+", "-"))):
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
            if not raw.startswith(("+", "-")):
                if negative:
                    value = -abs(value)
                elif positive:
                    value = abs(value)
            statistic = _statistic(prefix + anchor.group() + before + after)
            if pair_ids and statistic is None:
                # В примере усилия проверяем пару, а не сводку всех пар.
                pass
            elif not pair_ids and statistic is None and re.search(r"среднее\s+(?:различие|разница)", prefix):
                statistic = "mean"
            checked += _check_difference(context, activity_id, metric, raw, value, statistic, pair_ids, line, errors, warnings)
    return checked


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

    checks["ftp_numeric_claims"] = _validate_labeled_number(
        text, context,
        pattern=re.compile(rf"\b(?:ftp(?!\s*/\s*кг)|функциональн\w+\s+порог\w*)\D{{0,60}}(?P<value>{_NUMBER})(?![\d.,])(?!\s*(?:вт\s*/\s*кг|w\s*/\s*kg|кг))\s*(?:вт|w)?", re.IGNORECASE),
        field_names={"ftp"},
        label="ftp",
        errors=errors,
        warnings=warnings,
        absolute_tolerance=1.0,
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

    checks["drift_numeric_claims"] = _validate_drift(
        text, context, errors, warnings
    )

    checks["historical_difference_signs"] = _validate_difference_signs(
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