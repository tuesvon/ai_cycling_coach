"""H2: deterministic Russian factual report from the accepted H1 registry.

No I/O, model calls, raw context or recalculation of analytics. Section traces
refer to the snapshot's H1 fact IDs, not to globally stable identifiers.
"""
from collections import Counter
import math
import re

from src.assistant.workout_report_facts import SCHEMA_VERSION

RENDERER_VERSION = "workout_report_renderer_v1"
POWER = "/structural/load_profile/average_power"
FTP = "/ftp_info/ftp"
RELATIVE = "/derived/workout/average_power_ftp_percent"
UNITS = {"watt": "Вт", "bpm": "уд/мин", "rpm": "об/мин", "kilojoule": "кДж",
         "watt_per_bpm": "Вт/(уд/мин)", "second": "с", "minute": "мин", "day": "дн.",
         "percentage_point": "п.п.", "percent": "%", "ratio": "", "count": "",
         "score": "балл", "celsius": "°C", "rpe_0_10": "/10"}
STATUS = {"ok": "анализ выполнен", "partial": "анализ с ограничениями",
          "insufficient_data": "недостаточно пригодных данных", "no_aerobic_segments": "нет подходящих стабильных аэробных сегментов",
          "no_comparable_workouts": "нет сопоставимых исторических тренировок", "no_work_blocks": "нет распознанных интенсивных блоков",
          "power_ignored": "мощность исключена", "not_comparable": "несопоставимо", "not_applicable": "метод неприменим",
          "unavailable": "анализ недоступен", "error": "ошибка анализа", "limited": "ограниченная сопоставимость",
          "preliminary": "предварительная сопоставимость", "matched": "соответствие найдено",
          "no_detected_match": "соответствие не обнаружено", "close_to_target": "близко к цели",
          "variable_execution": "переменное исполнение", "strong": "сильное соответствие",
          "efficiency_increased": "EF во второй половине сегмента выше",
          "efficiency_decreased": "EF во второй половине сегмента ниже",
          "efficiency_unchanged": "изменение EF не выявлено с точностью округления",
          "not_drift_candidate_by_power": "профиль мощности не подходит для расчёта дрейфа",
          "insufficient_duration": "недостаточная длительность сегмента",
          "incomplete_previous_load": "неполные данные предыдущей нагрузки",
          "different_previous_load": "разная предыдущая нагрузка",
          "partial_aerobic_analysis": "аэробный анализ выполнен с ограничениями",
          "short_effort": "короткое усилие", "insufficient_checkpoint_data": "недостаточно данных контрольной точки"}
LABELS = {"recovery": "восстановление", "endurance": "выносливость", "tempo": "темпо",
          "threshold": "порог", "vo2max": "VO2max", "vo2_max": "VO2max", "anaerobic": "анаэробная",
          "neuromuscular": "нейромышечная", "sweet_spot": "sweet spot", "active_recovery": "активное восстановление"}
STATUS.update({"indoor": "в помещении", "outdoor": "на улице", "interval": "интервальный",
 "variable": "переменный", "steady": "равномерный", "different_baseline_heart_rate": "разная исходная ЧСС",
 "different_full_effort_duration": "разная длительность усилий", "different_window_power": "разная мощность окон",
 "limited_effort_match_coverage": "ограниченное покрытие сопоставления", "missing_temperature": "нет данных температуры",
 "unknown_temperature": "неизвестная температура", "unknown_power_meter": "неизвестный измеритель мощности",
 "nested_structure_not_fully_compared": "вложенная структура сопоставлена не полностью",
 "short_effort_heart_rate_lag": "запаздывание ЧСС на коротком усилии", "different_end_heart_rate": "разная конечная ЧСС",
 "different_preceding_effort_duration": "разная длительность предыдущего усилия",
 "different_preceding_effort_power": "разная мощность предыдущего усилия", "different_recovery_power": "разная мощность восстановления",
 "different_comparison_family": "разный тип нагрузки", "different_duration": "разная длительность",
 "different_accumulated_load": "разная накопленная нагрузка", "incomplete_accumulated_load": "неполные данные накопленной нагрузки",
 "target_analysis_unavailable_or_partial": "анализ задания недоступен или неполон",
 "partial_interval_comparison": "интервальное сравнение ограничено", "aerobic_history_limited_or_unavailable": "аэробная история ограничена или недоступна"})
LABELS["high_intensity"] = "высокая интенсивность"
STATUS.update(LABELS)
STATUS.update({
    "mixed_sliding_v1": "скользящие окна с сопоставлением профиля нагрузки",
    "mixed_sliding_profile_limited": "предварительное сопоставление переменных профилей; запаздывание ЧСС не устранено",
    "mixed_excessive_intensity": "превышен допустимый объём интенсивной нагрузки",
    "fit_records_removed_by_preparation": "часть исходных записей исключена при подготовке FIT",
    "unaligned_fit_timestamps": "записи вне секундной шкалы",
    "invalid_fit_timestamps": "некорректная шкала времени FIT",
    "missing_fit_records": "нет FIT-записей", "missing_power_records": "нет пригодных записей мощности",
    "invalid_or_missing_ftp": "FTP отсутствует или некорректен",
    "incomplete_power_recording": "неполные записи мощности",
    "heart_rate_ignored": "ЧСС исключена", "incomplete_heart_rate_recording": "неполные записи ЧСС",
    "band_load_v1": "ограниченное сопоставление диапазонов нагрузки",
    "band_load_limited": "предварительное сопоставление диапазонов нагрузки, не строгий профиль",
    "observed_prefix_work_limited": "накопленная работа сопоставлена по наблюдаемым данным с пропусками, не полная работа",
    "normalized_power_unavailable": "расчёт NP недоступен",
    "no_eligible_variable_hr_windows": "нет пригодных парных окон мощности и ЧСС",
    "variable_window_method_not_classical_drift": "оконный метод не является классическим аэробным дрейфом",
    "heart_rate_lag_not_eliminated": "запаздывание ЧСС не устранено полностью",
    "maximum_cardinality_matching": "максимальное количество непересекающихся пар среди допустимых связей; не оптимизация суммарной близости",
    "greedy_variable_matching": "жадное сопоставление окон, без гарантии оптимума",
    "within_workout_accumulated_load_differs": "накопленная нагрузка внутри тренировки различается",
    "insufficient_variable_pairs": "недостаточно сопоставленных окон",
    "incomplete_cadence_comparison": "неполная сопоставимость каденса",
    "different_environment": "разные условия помещения и улицы", "unknown_environment": "неизвестные условия",
    "different_power_meter": "разные измерители мощности", "different_temperature": "различается температура",
    "invalid_or_duplicate_history_identity": "некорректная или повторная запись истории",
    "outside_variable_history_period": "за пределами исторического периода",
    "insufficient_current_variable_windows": "недостаточно окон текущей тренировки",
    "incomplete_power": "неполное окно мощности", "average_outside_band": "средняя мощность вне рабочего диапазона",
    "variable_outside_wide_band": "недостаточная доля мощности в расширенном диапазоне",
    "high_power_inside_window": "высокая мощность в окне", "missing_previous_power": "неполные предыдущие записи мощности",
    "recent_high_power": "недавняя высокая мощность", "missing_paired_heart_rate": "неполные парные записи ЧСС",
    "paired_power_outside_band": "парная мощность вне рабочего диапазона",
})
AVAILABILITY = {"unavailable": "нет данных / расчёт недоступен", "excluded": "исключено из анализа", "invalid": "некорректное значение"}


def _safe(value):
    # Treat athlete/workout labels as data, not Markdown headings or HTML.
    return re.sub(r"([\\`*_{}\[\]<>|])", r"\\\1", " ".join(str(value).split()))


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def index_report_facts(registry):
    """Validate the H1 boundary and return a read-only-by-convention index."""
    if not isinstance(registry, dict) or registry.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported facts registry")
    if type(registry.get("report_available")) is not bool or not isinstance(registry.get("facts"), list):
        raise ValueError("invalid registry envelope")
    if registry.get("source_context_version") != "workout_llm_v2" and not (
            registry.get("source_context_version") is None and registry["report_available"] is False):
        raise ValueError("unsupported source context version")
    index = {}
    for fact in registry["facts"]:
        if not isinstance(fact, dict):
            raise ValueError("invalid fact")
        key = fact.get("fact_id")
        if not isinstance(key, str) or not key.startswith("/") or key in index:
            raise ValueError("missing or duplicate fact ID")
        status = fact.get("availability")
        unit = fact.get("unit")
        if not isinstance(fact.get("scope"), str) or not fact["scope"]:
            raise ValueError("invalid fact scope")
        if status not in {"available", *AVAILABILITY} or unit not in {None, *UNITS}:
            raise ValueError("invalid fact status or unit")
        value = fact.get("value")
        if status == "available":
            if unit is not None and not _number(value):
                raise ValueError("invalid available numeric fact")
            if unit == "count" and (type(value) is not int or value < 0):
                raise ValueError("invalid count")
            if unit == "ratio" and not 0 <= value <= 1:
                raise ValueError("invalid ratio")
            if unit is None and not (isinstance(value, (str, bool)) or
                    isinstance(value, list) and all(isinstance(v, str) for v in value)):
                raise ValueError("invalid available label fact")
        elif value is not None:
            raise ValueError("unavailable fact has value")
        if not isinstance(fact.get("source_paths"), list) or not all(isinstance(p, str) for p in fact["source_paths"]):
            raise ValueError("invalid fact provenance")
        index[key] = fact
    if "/report_available" in index and (index["/report_available"].get("availability") != "available" or
            index["/report_available"]["value"] is not registry["report_available"]):
        raise ValueError("contradictory report availability")
    return index


def _decimal(value, digits=2, signed=False):
    if value == 0:
        return "0"
    if type(value) is int:
        raw = str(value)
    else:
        raw = f"{value:.{digits}f}".rstrip("0").rstrip(".")
        if raw in {"-0", "0"} and value != 0:
            raw = f"{value:.8g}"
    if signed and value > 0:
        raw = "+" + raw
    return raw.replace("-", "−").replace(".", ",")


def format_report_fact(fact, *, duration=False, signed=False, status=False):
    if fact["availability"] != "available":
        return AVAILABILITY[fact["availability"]]
    value, unit = fact["value"], fact["unit"]
    if unit is None:
        if type(value) is bool:
            return "да" if value else "нет"
        if isinstance(value, list):
            return "; ".join(_safe(STATUS.get(v, v)) for v in value) if value else "не указаны"
        return _safe(STATUS.get(value, value) if status else value)
    if duration and unit == "second" and value >= 0 and value == int(value):
        h, rem = divmod(int(value), 3600)
        m, s = divmod(rem, 60)
        return f"{h} ч {m:02d} мин {s:02d} с" if h else f"{m} мин {s:02d} с"
    if unit == "ratio":
        return _decimal(value * 100) + "%"
    digits = 6 if unit == "watt_per_bpm" else 2
    raw = _decimal(value, digits, signed or bool(fact.get("direction")))
    suffix = UNITS[unit]
    return raw + (suffix if suffix in {"%", "/10"} else " " + suffix if suffix else "")


class _Section:
    def __init__(self, index, section_id, title):
        self.index = index
        self.section_id = section_id
        self.title = title
        self.lines = []
        self.used = []

    def get(self, path, **kwargs):
        fact = self.index.get(path)
        if fact is None:
            return "не предоставлено"
        self.used.append(path)
        return format_report_fact(fact, **kwargs)

    def add(self, label, path, *, missing=False, **kwargs):
        if path in self.index or missing:
            self.lines.append(f"- {label}: {self.get(path, **kwargs).rstrip(chr(46))}.")

    def row(self, fields):
        parts = [f"{label}: {self.get(path, **options)}" for label, path, options in fields if path in self.index]
        if parts:
            self.lines.append("- " + "; ".join(parts) + ".")

    def finish(self):
        return {"section_id": self.section_id, "text": "## " + self.title + "\n" + "\n".join(self.lines),
                "fact_ids": list(dict.fromkeys(self.used))}


def _rows(index, prefix):
    base = prefix.rstrip("/") + "/"
    found = {p[len(base):].split("/", 1)[0] for p in index if p.startswith(base) and p[len(base):].split("/", 1)[0].isdigit()}
    return [base + n for n in sorted(found, key=int)]


def _children(index, prefix):
    base = prefix.rstrip("/") + "/"
    return sorted({p[len(base):].split("/", 1)[0] for p in index if p.startswith(base)})


def _available(index, path):
    fact = index.get(path, {})
    return fact.get("value") if fact.get("availability") == "available" else None


def _fields(prefix, items):
    return [(label, prefix + "/" + key, opts) for label, key, opts in items]


def _labels(prefix, pairs):
    return _fields(prefix, [(label, key, {}) for label, key in pairs])


def _overview(index):
    s = _Section(index, "overview", "Общая оценка")
    for label, path, options in [
        ("Тренировка", "/workout/name", {}), ("Дата", "/workout/start_date", {}),
        ("Статус", "/status/status", {"status": True}),
        ("Длительность классифицированных записей мощности (не полная длительность тренировки)", "/structural/load_profile/duration_seconds", {"duration": True}),
        ("Средняя мощность", POWER, {}), ("FTP на дату тренировки", FTP, {}),
        ("Источник FTP", "/ftp_info/source", {}), ("Средняя мощность от FTP", RELATIVE, {}),
        ("Условия", "/conditions/environment", {"status": True}), ("Температура", "/conditions/average_temperature", {}),
        ("Измеритель мощности", "/conditions/power_meter", {}), ("Субъективная нагрузка (RPE)", "/conditions/rpe", {})]:
        s.add(label, path, missing=path in {POWER, FTP, RELATIVE}, **options)
    return s


def _structure(index):
    s = _Section(index, "structure", "Профиль нагрузки")
    s.add("Статус", "/structural/status", status=True)
    s.add("Тип профиля мощности", "/structural/load_profile/power_pattern", status=True)
    s.add("Доминирующая зона", "/structural/load_profile/dominant_power_zone", status=True)
    s.add("Коэффициент вариации мощности", "/structural/load_profile/power_cv_percent")
    base = "/structural/load_profile/power_zone_distribution"
    for key in _children(index, base):
        prefix = base + "/" + key
        name = key.replace("~1", "/").replace("~0", "~")
        s.row(_labels(prefix, [("Зона " + _safe(LABELS.get(name, name)), "percent"), ("время", "seconds")]))
    s.row(_labels("/structural/effort_structure", [("Распознанные основные усилия", "root_efforts_count"), ("вложенные усилия", "nested_efforts_count")]))
    s.add("Найдено структурно похожих тренировок", "/structural/similar_workouts_found")
    for p in _rows(index, "/structural/similar_workouts"):
        s.row(_labels(p, [("Структурный аналог", "start_date"), ("название", "activity_name"),
                          ("ID", "activity_id"), ("балл сходства", "similarity_score")]))
    s.lines.append("Структурное сходство описывает нагрузку, а не доказывает физиологическое сходство или наличие плана.")
    return s


def _target(index):
    s = _Section(index, "target", "Выполнение задания")
    s.add("Статус", "/target/status", status=True, missing=True)
    s.row(_labels("/target/summary", [("Целевые усилия", "target_efforts_count"), ("структурно сопоставлено", "matched_efforts_count"),
                                      ("не сопоставлено", "unmatched_efforts_count"), ("сильные совпадения", "strong_matches_count")]))
    for group, label in [("execution_quality", "Качество исполнения"), ("structural_matching", "Структурное соответствие")]:
        base = "/target/" + group
        for key in _children(index, base):
            decoded = key.replace("~1", "/").replace("~0", "~")
            s.add(label + " — " + _safe(STATUS.get(decoded, decoded)), base + "/" + key)
    for p in _rows(index, "/target/target_efforts"):
        s.row(_labels(p, [("Целевой блок", "target_block_id"), ("целевая мощность", "target_power"), ("длительность задания", "target_duration_seconds")]) +
              _fields(p, [("качество исполнения", "execution_quality/status", {"status": True}),
                          ("структурное соответствие", "matching_status", {"status": True})]) +
              _labels(p, [("фактическая мощность целевого окна", "execution/average_actual_power"), ("ЧСС целевого окна", "physiological_window/window_metrics/average_heart_rate"),
                          ("покрытие сравнения", "execution/comparison_coverage_ratio"),
                          ("доля времени в цели", "execution/within_target_percent"),
                          ("коэффициент исполнения", "execution/execution_ratio_percent")]) +
              _fields(p, [("отклонение от цели", "execution/average_signed_difference_watts", {"signed": True})]))
    s.add("Опущено подробностей целевых блоков в контексте", "/target/omitted_target_efforts_count")
    s.lines.append("Отсутствие распознанного соответствия не означает невыполнение задания.")
    return s


def _variable_window_report(s, *, compact=False):
    """Append independent 19.7 evidence; never present it as measured drift."""
    index = s.index
    p = "/variable_aerobic"
    if p+"/status" not in index:
        return
    s.lines.append("### Дополнительная оценка переменной мощности")
    s.add("Статус", p+"/status", status=True)
    d = p+"/diagnostics"
    q = p+"/summary"
    w = p+"/windows_summary"
    b = p+"/bursts"
    mixed = _available(index, w+"/window_mode") == "mixed_sliding_v1"
    if mixed:
        s.add("Режим окон", w+"/window_mode", status=True)
        s.add("Пригодные окна строгого режима", w+"/strict_physiology_windows_count")
        s.lines.append("Допускаются ограниченные включения высокой мощности; сопоставляются текущий и предшествующий профили, без поправки ЧСС на запаздывание.")
    if compact:
        s.row(_labels(d, [("Покрытие мощности в наблюдаемом интервале FIT", "power_coverage_ratio"),
                            ("Покрытие ЧСС", "heart_rate_coverage_ratio")]))
        s.row(_labels(q, [("NP (расчёт по FIT)", "normalized_power_watts"), ("NP/AP", "np_ap_percent"),
                          ("Наблюдаемая работа", "mechanical_work_kj"), ("Нулевая мощность", "coasting_ratio")]))
        s.row(_labels(q, [("Время в рабочем диапазоне 55–75% FTP", "aerobic_range_seconds"),
                          ("Время выше диапазона", "above_aerobic_seconds")]))
        s.add("Короткие ограниченные с обеих сторон включения ≥95% FTP, 3–60 с", b+"/short_bursts_count")
    else:
        s.add("Метод", p+"/method")
        s.row(_labels(d, [("Исходные записи", "raw_records_count"), ("Подготовленные записи", "indexed_records_count"),
                          ("Записи на секундной шкале", "aligned_seconds_count"), ("Исключено при подготовке", "dropped_records_count"),
                          ("Вне секундной шкалы", "unaligned_records_count")]))
        s.row(_labels(d, [("Интервал от первой до последней записи (не полная длительность)", "observed_span_seconds"),
                          ("Пропущенные секунды времени", "missing_timestamp_seconds"), ("Пригодные секунды мощности", "power_seconds"),
                          ("Без пригодной мощности", "missing_power_seconds")]))
        s.row(_labels(d, [("Покрытие мощности", "power_coverage_ratio"), ("Покрытие ЧСС", "heart_rate_coverage_ratio"),
                          ("Покрытие каденса", "cadence_coverage_ratio")]))
        s.row(_labels(q, [("Средняя мощность наблюдаемых записей", "average_power_watts"), ("NP (расчёт по FIT)", "normalized_power_watts"),
                          ("NP/AP", "np_ap_percent"), ("CV мощности", "power_cv_percent"), ("Наблюдаемая работа", "mechanical_work_kj")]))
        s.lines.append("NP — расчёт по 30-секундным скользящим средним без заполнения пропусков, NP/AP — отношение в процентах. Не значение с устройства.")
        s.row(_labels(q, [("Нулевая мощность", "coasting_seconds"), ("Доля нулевой мощности среди пригодных записей", "coasting_ratio"),
                          ("Ниже рабочего диапазона", "below_aerobic_seconds"), ("Рабочий диапазон 55–75% FTP", "aerobic_range_seconds"),
                          ("Выше диапазона", "above_aerobic_seconds"), ("Высокая мощность ≥95% FTP", "high_intensity_seconds")]))
        s.lines.append("Рабочий диапазон — фиксированный порог этой методики, не персональная настройка зон. Нулевая мощность сама по себе не доказывает движение накатом.")
        s.row(_labels(q, [("Наблюдаемые выходы выше диапазона", "above_aerobic_runs_count"),
                          ("Ограниченные с двух сторон выходы 3–60 с", "short_above_aerobic_runs_count")]))
        s.row(_labels(b, [("Все наблюдаемые серии ≥95% FTP", "high_intensity_runs_count"), ("Короткие включения 3–60 с", "short_bursts_count"),
                          ("Длительные включения >60 с", "sustained_efforts_count"), ("Отдельные всплески <3 с", "isolated_high_power_runs_count"),
                          ("Неизвестны границы серии", "unbounded_effort_runs_count")]))
        s.lines.append("Серии с пропущенной границей не классифицированы как короткие/длительные. Это обнаружение по мощности, не распознавание задания.")
        for row in _rows(index, b+"/examples"):
            s.row(_labels(row, [("Пример короткого включения, смещение от первой записи", "start_offset_seconds"),
                ("длительность", "duration_seconds"), ("средняя мощность", "average_power_watts"), ("пик", "peak_power_watts"),
                ("предыдущие 120 с, мощность", "previous_power_watts"), ("после предыдущего короткого включения", "since_previous_short_seconds")]))
            s.row(_labels(row, [("ЧСС за 30 с до включения", "heart_rate_before_bpm"), ("ЧСС во время включения", "heart_rate_during_bpm")]))
            for cp in _rows(index, row+"/checkpoints"):
                s.row(_labels(cp, [("Наблюдение после окончания, секунд", "seconds_after"), ("мощность последних 10 с", "power_watts"),
                                   ("ЧСС последних 10 с", "heart_rate_bpm")]))
        s.add("Не показано примеров коротких включений", b+"/omitted_short_examples_count")
        s.lines.append("Контрольные точки описывают наблюдаемую реакцию при известной мощности, не стандартизированную скорость восстановления.")
    s.row(_labels(w, [("Пригодные окна мощности", "eligible_power_windows_count"), ("Окна с пригодной ЧСС", "physiology_windows_count"),
                       ("Длительность окна", "window_seconds"), ("Парные секунды принятых окон", "paired_seconds")]))
    s.row(_labels(w, [("Средняя парная мощность окон", "average_paired_power_watts"), ("Средняя парная ЧСС окон", "average_heart_rate_bpm"), ("Отношение мощности к ЧСС окон", "paired_power_to_hr_ratio")]))
    if not compact:
        s.add("Покрытие парными измерениями всех пригодных окон мощности", w+"/eligible_pair_coverage_ratio")
        s.add("Предшествующий интервал для сопоставления профиля" if mixed else "Предшествующий интервал без высокой мощности", w+"/previous_seconds")
        for key in _children(index, w+"/rejected_window_counts"):
            s.add("Отсечённые окна — "+STATUS.get(key,key), w+"/rejected_window_counts/"+key)
    v = p+"/within_workout"
    s.row(_fields(v, [("Сопоставление поздних и ранних окон", "status", {"status": True})]) +
          _labels(v, [("Пар", "matched_pairs_count"), ("Минимум для числового вывода", "minimum_pairs_count"),
                      ("Средняя разница мощности", "mean_power_difference_watts"), ("Средняя разница ЧСС", "mean_heart_rate_difference_bpm"), ("Среднее изменение отношения мощности к ЧСС по парам", "mean_window_efficiency_change_percent")]))
    if _available(index, v+"/comparison_policy") == "band_load_v1":
        s.add("Метод сопоставления", v+"/comparison_policy", status=True)
    if not compact:
        s.row(_labels(v, [("Ранние окна", "early_windows_count"), ("Поздние окна", "late_windows_count"),
                          ("Средняя абсолютная разница мощности", "mean_absolute_power_difference_watts"),
                          ("Разница предыдущей мощности", "mean_previous_power_difference_watts"),
                          ("Разница накопленной работы", "mean_accumulated_work_difference_kj"),
                          ("Пар с каденсом", "cadence_comparable_pairs_count"), ("Разница каденса", "mean_cadence_difference_rpm")]))
        s.add("Ограничения оконного сравнения", v+"/limitations")
        h = p+"/history_summary"
        s.row(_labels(h, [("Исторический период, дней", "period_days"), ("Кандидаты", "candidate_workouts_count"),
                          ("Проанализировано", "compared_workouts_count"), ("Заблокировано по условиям", "blocked_workouts_count"),
                          ("Недостаточно пар", "insufficient_workouts_count"), ("Пригодные аналоги", "comparable_workouts_count"),
                          ("Не показано пригодных аналогов", "omitted_workouts_count")]))
        for key in _children(index, h+"/skipped_reason_counts"):
            s.add("Причина исключения из оконной истории (причины могут пересекаться) — "+STATUS.get(key,key), h+"/skipped_reason_counts/"+key)
    history = _rows(index, p+"/history")
    for row in history[:1] if compact else history:
        s.row(_labels(row, [("Оконный исторический аналог", "start_date"), ("ID", "activity_id"), ("Пар", "matched_pairs_count"),
                            ("Средняя разница мощности", "mean_power_difference_watts"), ("Средняя разница ЧСС", "mean_heart_rate_difference_bpm"), ("Среднее изменение отношения мощности к ЧСС по парам", "mean_window_efficiency_change_percent")]))
        if not compact:
            s.row(_labels(row, [("FTP аналога", "candidate_ftp"), ("Источник FTP аналога", "ftp_source"),
                                ("Окна текущей тренировки", "reference_windows_count"), ("Окна аналога", "candidate_windows_count"),
                                ("Пар с каденсом", "cadence_comparable_pairs_count"), ("Разница каденса", "mean_cadence_difference_rpm"),
                                ("Разница предыдущей мощности", "mean_previous_power_difference_watts"),
                                ("Разница накопленной работы", "mean_accumulated_work_difference_kj")]))
        if _available(index, row+"/comparison_policy") == "band_load_v1":
            s.add("Метод сопоставления", row+"/comparison_policy", status=True)
            s.add("Пар с неполной накопленной работой", row+"/observed_prefix_pairs_count")
        s.add("Ограничения оконного аналога", row+"/limitations")
    if compact:
        s.add("Пригодные оконные аналоги (подробности в полном отчёте)", p+"/history_summary/comparable_workouts_count")
    else:
        s.add("Ограничения метода", p+"/limitations")
    s.lines.append("Разницы: поздние минус ранние окна или текущая тренировка минус историческая. Оконная оценка предварительная: это не классический аэробный дрейф и не доказательство изменения формы.")


def _aerobic(index):
    s = _Section(index, "aerobic", "Физиологическая реакция и аэробный дрейф")
    s.add("Статус аэробного анализа", "/aerobic/status", status=True, missing=True)
    rows = _rows(index, "/aerobic/segments")
    if not rows:
        s.lines.append("Нет переданных подходящих сегментов для оценки аэробного дрейфа; это не означает отсутствие аэробной нагрузки.")
    for p in rows:
        s.lines.append("### Сегмент " + s.get(p + "/segment_id"))
        s.row(_labels(p, [("Длительность", "duration_minutes"), ("мощность", "metrics/average_power"),
                          ("ЧСС", "metrics/average_heart_rate"), ("каденс", "metrics/average_cadence"), ("EF", "efficiency/efficiency_factor")]))
        path = p + "/drift/drift_percent"
        s.add("Аэробный дрейф сегмента", path, missing=True, signed=True)
        s.add("Статус расчёта дрейфа", p + "/drift/status", status=True)
        val = _available(index, path)
        direction = _available(index, p + "/drift/interpretation/direction")
        expected = "efficiency_increased" if val is not None and val < 0 else "efficiency_decreased" if val is not None and val > 0 else "efficiency_unchanged"
        if val is not None and direction == expected:
            s.add("Интерпретация", p + "/drift/interpretation/direction", status=True)
        elif val is not None:
            s.lines.append("Направление интерпретации не подтверждено согласованными фактами.")
        else:
            s.add("Причины недоступности дрейфа", p + "/drift/reasons")
        for half, label in [("first_half", "Первая половина"), ("second_half", "Вторая половина")]:
            s.row(_labels(p + "/drift/" + half, [(label + " — EF", "efficiency_factor"), ("парная мощность", "average_paired_power"),
                                                   ("парная ЧСС", "average_paired_heart_rate"), ("покрытие", "paired_coverage_ratio")]))
        s.row(_labels(p, [("Накопленная работа перед сегментом", "accumulated_load/total_work_kj"),
                          ("наблюдаемая работа перед сегментом", "accumulated_load/observed_work_kj"), ("предыдущая нагрузка", "previous_load/work_kj")]))
        s.add("Ограничения качества сегмента", p + "/quality/limitations")
        s.add("Ограничение интерпретации дрейфа", p + "/drift/interpretation/limitation")
        s.lines.append("Дрейф относится только к этому сегменту; он не доказывает изменение физической формы и не описывает всю тренировку.")
    _variable_window_report(s)
    return s


def _analogue_title(s, p):
    return s.get(p + "/start_date") + " | " + s.get(p + "/activity_name") + " | ID: " + s.get(p + "/activity_id")


def _aerobic_pair(s, p, historical):
    # Reference minus candidate in both contracts; progression reference is later.
    left, right = s.get(p + "/reference/segment_id"), s.get(p + "/candidate/segment_id")
    s.lines.append("Сегменты: " + left + " минус " + right + (" (текущий минус исторический)." if historical else " (поздний минус базовый)."))
    s.row(_labels(p + "/differences", [("Разница мощности", "average_power_watts"), ("разница ЧСС", "heart_rate_bpm"),
                                          ("изменение EF", "efficiency_change_percent"), ("разница длительности", "duration_seconds"),
                                          ("разница накопленной работы", "accumulated_work_kj"), ("разница дрейфа", "drift_difference_pp")]))
    s.row(_fields(p + "/quality", [("Качество", "quality", {"status": True}), ("сопоставимость ЧСС", "heart_rate_comparable", {}),
                                    ("ограничения", "limitations", {}), ("блокирующие факторы", "blockers", {})]))


def _history_aerobic(index):
    s = _Section(index, "aerobic_history", "Исторические аэробные сравнения")
    s.add("Статус", "/aerobic_history/status", status=True, missing=True)
    for group, heading in [("primary_comparisons", "Основные аналоги"), ("supporting_comparisons", "Дополнительный контекст (не основные аналоги)")]:
        s.lines.append("### " + heading)
        rows = _rows(index, "/aerobic_history/" + group)
        if not rows:
            s.lines.append("Нет переданных сопоставлений в этой группе.")
        for p in rows:
            s.lines.append("**" + _analogue_title(s, p) + "**")
            s.row(_labels(p, [("Сопоставленные пары сегментов", "matched_pairs_count"), ("балл сходства", "similarity_score")]))
            s.row(_labels(p, [("Средняя разница мощности", "average_power_difference_watts"), ("средняя разница ЧСС", "average_heart_rate_difference_bpm"),
                              ("среднее изменение EF", "average_efficiency_change_percent"), ("средняя разница дрейфа", "average_drift_difference_pp")]))
            s.add("Ограничения аналога", p + "/limitations")
            s.add("Блокирующие факторы", p + "/blockers")
            for pair in _rows(index, p + "/pairs"):
                s.lines.append("Пример пары (не полная выборка):")
                _aerobic_pair(s, pair, True)
            s.add("Опущено примеров пар в контексте", p + "/omitted_pair_examples_count")
    s.add("Опущено аналогов в контексте", "/aerobic_history/omitted_comparisons_count")
    s.lines.append("Агрегаты не вычисляются по показанным примерам. Разницы: текущая тренировка минус исторический аналог.")
    return s


def _stats(s, prefix, label):
    s.row(_labels(prefix, [(label + " — размер выборки", "count"), ("среднее", "mean"), ("медиана", "median"), ("минимум", "minimum"), ("максимум", "maximum")]))


def _history_interval(index):
    s = _Section(index, "interval_history", "Исторические интервальные сравнения")
    s.add("Статус", "/intervals/status", status=True, missing=True)
    rows = _rows(index, "/intervals/comparisons")
    if not rows:
        s.lines.append("Нет переданных интервальных сопоставлений.")
    for p in rows:
        s.lines.append("### " + _analogue_title(s, p))
        s.row(_labels(p, [("Сопоставленные пары", "matched_pairs_count"), ("проанализированные пары", "analyzed_pairs_count"),
                          ("пропущенные пары", "skipped_pairs_count"), ("пары с сопоставимой ЧСС", "summary/heart_rate_comparable_pairs")]))
        _stats(s, p + "/summary/power_difference_watts", "Разница мощности")
        _stats(s, p + "/summary/heart_rate_difference_bpm", "Разница ЧСС")
        for group, title in [("quality_distribution", "Качество"), ("limitations_distribution", "Ограничение")]:
            base = p + "/summary/" + group
            for key in _children(index, base):
                label = key.replace("~1", "/").replace("~0", "~")
                s.add(title + " — " + _safe(STATUS.get(label, label)), base + "/" + key)
        for pair in _rows(index, p + "/pair_examples"):
            s.lines.append("Пример пары (текущее усилие минус историческое): " + s.get(pair + "/reference_effort_id") + " минус " + s.get(pair + "/candidate_effort_id"))
            s.row(_labels(pair + "/differences", [("Разница мощности", "average_power_watts"), ("разница ЧСС", "average_heart_rate_bpm")]))
            s.row(_fields(pair + "/quality", [("Качество", "quality", {"status": True}), ("сопоставимость ЧСС", "heart_rate_comparable", {}), ("ограничения", "limitations", {})]))
        s.add("Опущено примеров пар в контексте", p + "/omitted_pair_examples_count")
    s.add("Опущено аналогов в контексте", "/intervals/omitted_comparisons_count")
    s.lines.append("Разницы: текущая тренировка минус исторический аналог. Размер выборки каждого показателя может отличаться от общего количества пар.")
    return s


def _progression(index):
    s = _Section(index, "progression", "Внутритренировочное сравнение")
    p = "/aerobic_history/within_workout_progression"
    s.add("Статус", p + "/status", status=True)
    rows = _rows(index, p + "/comparisons")
    if not rows:
        s.lines.append("Нет переданных сопоставлений сегментов внутри тренировки.")
    for row in rows:
        _aerobic_pair(s, row, False)
    s.add("Опущено примеров сравнений в контексте", p + "/omitted_comparison_examples_count")
    s.add("Общие ограничения", p + "/limitations")
    return s


def _recovery(index):
    s = _Section(index, "recovery", "Восстановление")
    s.add("Сопоставимые контрольные точки восстановления", "/intervals/summary/recovery_comparable_checkpoints", missing=True)
    for p in _rows(index, "/intervals/comparisons"):
        base = p + "/summary/recovery"
        checkpoints = _children(index, base)
        pairs = _rows(index, p + "/pair_examples")
        if not checkpoints and not any(pair + "/recovery/comparable_checkpoints" in index for pair in pairs):
            continue
        s.lines.append("### " + _analogue_title(s, p))
        for second in sorted(checkpoints, key=lambda x: (not x.isdecimal(), int(x) if x.isdecimal() else x)):
            if second.isdecimal():
                _stats(s, base + "/" + second + "/heart_rate_drop_difference_bpm", "Разница снижения ЧСС через " + second + " с (агрегат)")
        for pair in pairs:
            r = pair + "/recovery"
            if r + "/comparable_checkpoints" not in index:
                continue
            s.lines.append("Пример пары: " + s.get(pair + "/reference_effort_id") + " минус " + s.get(pair + "/candidate_effort_id"))
            s.add("Сопоставимые контрольные точки пары", r + "/comparable_checkpoints")
            for second in sorted(_children(index, r + "/comparable_by_second"), key=lambda x: (not x.isdecimal(), int(x) if x.isdecimal() else x)):
                if second.isdecimal():
                    s.row(_labels(r + "/comparable_by_second/" + second, [("Разница снижения ЧСС через " + second + " с", "heart_rate_drop_difference_bpm"), ("разница мощности восстановления", "recovery_power_difference_watts")]))
        s.add("Ограничения восстановления", p + "/recovery_limitations")
    s.lines.append("Ноль сопоставимых контрольных точек означает отсутствие пригодного сравнения, а не отсутствие физиологического восстановления.")
    return s


def _limitations(index):
    s = _Section(index, "limitations", "Ограничения данных")
    s.add("Полнота исторического покрытия", "/history_statistics/history_coverage_complete")
    s.row(_labels("/history_statistics", [("Исторические тренировки в выборке", "eligible_history_workouts"), ("с FIT", "history_workouts_with_fit"), ("без FIT", "missing_fit_count")]))
    s.add("Мощность исключена (условия)", "/conditions/ignore_power")
    s.add("ЧСС исключена (условия)", "/conditions/ignore_heart_rate")
    s.add("ЧСС исключена (полнота анализа)", "/completeness/heart_rate_ignored")
    s.add("Ограничения анализа", "/limitations")
    # Explicit invalid/excluded count is registry bookkeeping, not a physiological metric.
    counts = Counter(f["availability"] for f in index.values())
    if counts["invalid"] or counts["excluded"]:
        s.lines.append(f"Реестр содержит исключённые ({counts['excluded']}) и некорректные ({counts['invalid']}) записи; их исходные значения не используются.")
    s.lines.append("Изменение физической формы по этой тренировке не оценивалось.")
    return s


def render_workout_report_sections(facts_registry):
    """Return deterministic section text plus H1 evidence IDs; do not mutate inputs."""
    index = index_report_facts(facts_registry)
    if not facts_registry["report_available"]:
        s = _Section(index, "unavailable", "Отчёт недоступен")
        s.add("Статус", "/status/status", status=True)
        s.add("Причина", "/reason")
        s.lines.append("Недостаточно данных для достоверного тренировочного отчёта.")
        return [s.finish()]
    return [make(index).finish() for make in (_overview, _structure, _target, _aerobic, _history_aerobic,
                                               _history_interval, _progression, _recovery, _limitations)]


def render_workout_report(facts_registry):
    """H2 public text interface."""
    return "\n\n".join(section["text"] for section in render_workout_report_sections(facts_registry))


def render_compact_workout_sections(registry):
    """Separate short view, retaining provenance; no text slicing or recalculation."""
    index = index_report_facts(registry)
    if not registry["report_available"]:
        return render_workout_report_sections(registry)
    s = _Section(index, "compact_overview", "Тренировка")
    for label, path, opts in [("Название", "/workout/name", {}), ("Дата", "/workout/start_date", {}),
        ("Время записей мощности (не полная длительность)", "/structural/load_profile/duration_seconds", {"duration": True}),
        ("Средняя мощность", POWER, {}), ("FTP", FTP, {}), ("От FTP", RELATIVE, {}),
        ("Основная зона", "/structural/load_profile/dominant_power_zone", {"status": True})]:
        s.add(label, path, **opts)
    t = _Section(index, "compact_target", "Выполнение задания")
    t.add("Статус", "/target/status", status=True)
    if _available(index, "/target/status") in {"ok", "partial"}:
        t.add("Целевые блоки", "/target/summary/target_efforts_count")
        for k in _children(index, "/target/execution_quality"):
            t.add("Качество исполнения — " + STATUS.get(k, k), "/target/execution_quality/" + k)
        t.row(_labels("/target/summary", [("Структурно сопоставлено", "matched_efforts_count"),
                                         ("Не сопоставлено", "unmatched_efforts_count")]))
        for k in _children(index, "/target/structural_matching"):
            t.add("Структурное соответствие — " + STATUS.get(k, k), "/target/structural_matching/" + k)
        t.lines.append("Нераспознанное соответствие не означает невыполнение целевого блока.")
    else:
        t.lines.append("Недоступность оценки задания не доказывает, что спортсмен его пропустил.")
    a = _Section(index, "compact_aerobic", "Физиологическая реакция")
    a.add("Статус", "/aerobic/status", status=True)
    for p in _rows(index, "/aerobic/segments"):
        a.row(_fields(p, [("Сегмент", "segment_id", {}), ("Длительность", "duration_minutes", {}),
            ("Мощность", "metrics/average_power", {}), ("ЧСС", "metrics/average_heart_rate", {}),
            ("Дрейф", "drift/drift_percent", {}), ("Направление EF", "drift/interpretation/direction", {"status": True})]))
        if _available(index, p + "/drift/drift_percent") is None:
            a.add("Причины недоступности дрейфа", p + "/drift/reasons")
    a.lines.append("Дрейф относится только к соответствующему сегменту, не ко всей тренировке.")
    if (not _rows(index, "/aerobic_history/primary_comparisons") and not any(
            _available(index, p+"/drift/drift_percent") is not None for p in _rows(index,"/aerobic/segments"))):
        _variable_window_report(a, compact=True)
    h = _Section(index, "compact_history", "Сравнение с историей")
    for p in _rows(index, "/aerobic_history/primary_comparisons"):
        h.row(_labels(p, [("Основной аналог", "start_date"), ("ID", "activity_id"), ("Пар", "matched_pairs_count"),
            ("Средняя разница мощности", "average_power_difference_watts"), ("ЧСС", "average_heart_rate_difference_bpm"), ("EF", "average_efficiency_change_percent")]))
    for p in _rows(index, "/intervals/comparisons"):
        h.row(_labels(p, [("Интервальный аналог", "start_date"), ("ID", "activity_id"), ("Пар", "matched_pairs_count"),
            ("Пар с сопоставимой ЧСС", "summary/heart_rate_comparable_pairs"), ("Средняя разница мощности", "summary/power_difference_watts/mean"),
            ("Средняя разница ЧСС", "summary/heart_rate_difference_bpm/mean")]))
    h.lines.append("Разницы: текущая тренировка минус аналог. Сопоставимость ограничивает выводы; подробности в полном отчёте.")
    l = _Section(index, "compact_limits", "Ограничения")
    l.add("Полное покрытие истории", "/history_statistics/history_coverage_complete")
    l.add("Ограничения", "/limitations")
    l.add("Сопоставимые точки восстановления", "/intervals/summary/recovery_comparable_checkpoints")
    l.lines.append("Отсутствие сопоставимых точек не означает отсутствие восстановления. Изменение формы не оценивалось.")
    return [x.finish() for x in (s,t,a,h,l)]


COMPACT_MAX_CHARS = 3500


def bound_compact_report(registry, sections):
    """Keep whole sections or rebuild a concise factual core, never slice text.

    Full report is untouched. Every emitted numeric fact retains its source ID.
    """
    def length(rows):
        return len("\n\n".join(x["text"] for x in rows))
    if length(sections) <= COMPACT_MAX_CHARS:
        return sections
    index = index_report_facts(registry)
    if not registry["report_available"]:
        return [{"section_id": "compact_unavailable", "text": "Отчёт недоступен. Причины — в полном отчёте.", "fact_ids": []}]
    o = _Section(index, "compact_overview", "Тренировка")
    o.row(_labels("/workout", [("Дата", "start_date")]))
    o.row([("Средняя мощность", POWER, {}), ("FTP", FTP, {}), ("От FTP", RELATIVE, {})])
    t = _Section(index, "compact_target", "Задание")
    t.add("Статус", "/target/status", status=True)
    t.row(_labels("/target/summary", [("Целевых блоков", "target_efforts_count"), ("Структурно сопоставлено", "matched_efforts_count"), ("Не сопоставлено", "unmatched_efforts_count")]))
    t.row(_labels("/target/execution_quality", [("Близко к цели", "close_to_target"), ("Переменное исполнение", "variable_execution")]))
    t.lines.append("Структурное соответствие не равно исполнению задания.")
    a = _Section(index, "compact_aerobic", "Физиология")
    a.add("Статус", "/aerobic/status", status=True)
    drift_rows = _rows(index, "/aerobic/segments")
    available = [p for p in drift_rows if _available(index, p+"/drift/drift_percent") is not None]
    for p in available[:1]:
        a.row(_fields(p, [("Сегмент", "segment_id", {}), ("Длительность", "duration_minutes", {}), ("Дрейф", "drift/drift_percent", {}), ("EF", "drift/interpretation/direction", {"status": True})]))
    if not available:
        a.lines.append("Классический дрейф не рассчитан.")
        if drift_rows:
            a.add("Причины для первого сегмента", drift_rows[0]+"/drift/reasons")
    a.lines.append("Дрейф относится только к сегменту, не ко всей тренировке.")
    v = "/variable_aerobic"
    w = v+"/windows_summary"
    if v+"/status" in index:
        a.add("Режим окон", w+"/window_mode", status=True)
        a.row(_labels(w, [("Окон с ЧСС", "physiology_windows_count"), ("Строгих окон", "strict_physiology_windows_count")]))
        a.row(_labels(v+"/within_workout", [("Сопоставленных пар", "matched_pairs_count"), ("Δ мощности", "mean_power_difference_watts"), ("Δ ЧСС", "mean_heart_rate_difference_bpm"), ("Δ отношения мощность/ЧСС", "mean_window_efficiency_change_percent")]))
        a.lines.append("Поздние минус ранние окна; предварительное сравнение, не классический дрейф. Запаздывание ЧСС не устранено.")
    h = _Section(index, "compact_history", "История")
    for p in _rows(index, "/aerobic_history/primary_comparisons")[:2]:
        h.row(_labels(p, [("Аналог", "start_date"), ("Пар", "matched_pairs_count"), ("Δ мощности", "average_power_difference_watts"), ("Δ ЧСС", "average_heart_rate_difference_bpm"), ("Δ EF", "average_efficiency_change_percent")]))
    if not h.lines:
        for p in _rows(index, "/intervals/comparisons")[:1]:
            h.row(_labels(p, [("Аналог", "start_date"), ("Пар", "matched_pairs_count"), ("Пар ЧСС", "summary/heart_rate_comparable_pairs"), ("Δ мощности", "summary/power_difference_watts/mean"), ("Δ ЧСС", "summary/heart_rate_difference_bpm/mean")]))
    h.lines.append("Текущая минус историческая; сопоставимость ограничивает выводы.")
    l = _Section(index, "compact_limits", "Ограничения")
    l.add("Полное покрытие истории", "/history_statistics/history_coverage_complete")
    l.add("Сопоставимые точки восстановления", "/intervals/summary/recovery_comparable_checkpoints")
    l.lines.append("Недоступность сравнения не означает отсутствие восстановления. Изменение формы не оценивалось. Полные данные, ограничения и рекомендации — в расширенном отчёте.")
    core = [x.finish() for x in (o,t,a,h,l)]
    # Prefer preserving the concise core and add only complete coaching sections.
    for section in sections:
        if section["section_id"].startswith("coach_") and length(core+[section]) <= COMPACT_MAX_CHARS:
            core.append(section)
    if length(core) <= COMPACT_MAX_CHARS:
        return core
    # Defensive case: pathological source strings; never emit truncated claims.
    return [{"section_id": "compact_overflow", "text": "Краткое представление превышает допустимый объём. Используй полный отчёт: там сохранены факты, ограничения и выводы. Изменение формы не оценивалось.", "fact_ids": []}]
