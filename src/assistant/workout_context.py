from collections import Counter

from src.analytics.workout_classification import (
    is_valid_number,
)


MAX_HISTORICAL_WORKOUTS = 5
MAX_INTERVAL_PAIR_EXAMPLES = 2

LOW_SIMILARITY_THRESHOLD = 65


STATUS_EXPLANATIONS = {
    "ok": "Анализ выполнен",

    "partial": (
        "Анализ выполнен с ограничениями"
    ),

    "insufficient_data": (
        "Недостаточно пригодных данных"
    ),

    "no_aerobic_segments": (
        "Не обнаружено подходящих "
        "стабильных аэробных сегментов"
    ),

    "no_comparable_workouts": (
        "Не найдено сопоставимых "
        "исторических тренировок"
    ),

    "no_work_blocks": (
        "Нет целевых интенсивных блоков "
        "для интервального анализа"
    ),

    "power_ignored": (
        "Мощность исключена из анализа"
    ),

    "not_comparable": (
        "Данные не удовлетворяют "
        "критериям сопоставимости"
    ),

    "not_applicable": (
        "Метод неприменим к данной нагрузке"
    ),

    "unavailable": (
        "Анализ недоступен"
    ),

    "error": (
        "Ошибка получения или обработки данных"
    ),
}


def select_fields(data, fields):
    """
    Извлекает только необходимые поля.
    Не заменяет отсутствующие значения нулями.
    """
    if not isinstance(data, dict):
        return {}

    return {
        field: data[field]

        for field in fields

        if field in data
    }


def compact_status(
    status,
    explanation=None,
):
    """
    Преобразует технический статус
    в понятное описание.
    """
    if status == "not_implemented":
        status = "not_applicable"

    if status is None:
        status = "unavailable"

    return {
        "status": status,

        "explanation": (
            explanation

            or STATUS_EXPLANATIONS.get(
                status,
                "Смотри ограничения анализа",
            )
        ),
    }


def compact_aerobic_segment(segment):
    metrics = segment.get("metrics") or {}

    efficiency = segment.get("efficiency") or {}

    drift = segment.get("drift") or {}

    accumulated = segment.get(
        "accumulated_load"
    ) or {}

    previous_load = segment.get(
        "previous_load"
    ) or {}

    duration = segment.get("duration_seconds")

    return {
        "segment_id": segment.get("segment_id"),

        "status": compact_status(
            segment.get("status")
        ),

        "duration_minutes": (
            round(duration / 60, 2)
            if is_valid_number(duration)
            else None
        ),

        "target_power": segment.get(
            "target_power"
        ),

        "metrics": select_fields(
            metrics,
            (
                "average_power",
                "average_heart_rate",
                "max_heart_rate",
                "average_cadence",
                "work_kj",
                "heart_rate_coverage_ratio",
                "cadence_coverage_ratio",
            ),
        ),

        "efficiency": select_fields(
            efficiency,
            (
                "status",
                "method",
                "efficiency_factor",
                "average_paired_power",
                "average_paired_heart_rate",
                "paired_coverage_ratio",
            ),
        ),

        "drift": {
            **select_fields(
                drift,
                (
                    "status",
                    "method",
                    "drift_percent",
                    "heart_rate_difference_bpm",
                    "half_power_difference_percent",
                    "reasons",
                ),
            ),

            "first_half": select_fields(
                drift.get("first_half"),
                (
                    "average_paired_power",
                    "average_paired_heart_rate",
                    "efficiency_factor",
                ),
            ),

            "second_half": select_fields(
                drift.get("second_half"),
                (
                    "average_paired_power",
                    "average_paired_heart_rate",
                    "efficiency_factor",
                ),
            ),

            "interpretation": interpret_aerobic_drift(
                drift
            ),
        },

        "accumulated_load": select_fields(
            accumulated,
            (
                "status",
                "elapsed_seconds_before_segment",
                "total_work_kj",
                "observed_work_kj",
                "power_coverage_ratio",
                "observed_high_intensity_seconds",
                "seconds_since_last_observed_high_intensity",
            ),
        ),

        "previous_load": select_fields(
            previous_load,
            (
                "average_power",
                "average_heart_rate",
                "work_kj",
                "power_coverage_ratio",
                "complete_power",
                "complete_timing",
            ),
        ),

        "quality": segment.get("quality"),
    }


def compact_aerobic_analysis(analysis):
    return {
        **compact_status(
            analysis.get("status")
        ),

        "summary": analysis.get(
            "summary", {}
        ),

        "segments": [
            compact_aerobic_segment(
                segment
            )

            for segment in analysis.get(
                "segments", []
            )
        ],
    }


def compact_aerobic_comparison(comparison):
    quality = comparison.get(
        "comparison_quality"
    ) or {}

    reference = comparison.get(
        "reference"
    ) or {}

    candidate = comparison.get(
        "candidate"
    ) or {}

    profile_fields = (
        "segment_id",
        "duration_seconds",
        "average_power",
        "paired_heart_rate",
        "efficiency_factor",
        "drift_percent",
        "accumulated_work_kj",
        "previous_work_kj",
        "elapsed_seconds",
    )

    return {
        "status": comparison.get(
            "status"
        ),

        "reference": select_fields(
            reference,
            profile_fields,
        ),

        "candidate": select_fields(
            candidate,
            profile_fields,
        ),

        "differences": comparison.get(
            "differences", {}
        ),

        "quality": select_fields(
            quality,

            (
                "quality",
                "heart_rate_comparable",
                "blockers",
                "limitations",
                "power_difference_percent",
                "duration_difference_percent",
                "previous_work_difference_percent",
                "accumulated_work_difference_percent",
                "cadence_difference_rpm",
            ),
        ),

        "drift_comparable": comparison.get(
            "drift_comparable",
            False,
        ),
    }


def compact_historical_aerobic_workout(
    comparison,
    summary,
):
    similarity = (
        comparison.get("summary") or {}
    ).get("average_similarity_score")

    limitations = set()

    pairs = []

    for pair in comparison.get(
        "pairs", []
    ):
        details = compact_aerobic_comparison(
            pair["comparison"]
        )

        limitations.update(
            details["quality"].get(
                "limitations", []
            )
        )

        pairs.append({
            "similarity_score": (
                pair.get("similarity") or {}
            ).get("score"),

            **details,
        })

    weak_similarity = (
        similarity is None

        or similarity
        < LOW_SIMILARITY_THRESHOLD
    )

    return {
        "activity_id": comparison.get(
            "candidate_activity_id"
        ),

        "activity_name": comparison.get(
            "candidate_activity_name"
        ),

        "start_date": comparison.get(
            "candidate_start_date"
        ),

        "summary": summary,

        "similarity_score": similarity,

        "weak_similarity": weak_similarity,

        "interpretation_priority": (
            "supporting_context_only"

            if weak_similarity

            else "primary_comparison"
        ),

        "limitations": sorted(
            limitations
        ),

        "pairs": pairs,
    }


def compact_aerobic_history(history):
    summaries_by_id = {
        summary["activity_id"]: summary

        for summary in history.get(
            "historical_workout_summaries", []
        )
    }

    historical_workouts = []

    for comparison in history.get(
        "historical_comparisons", []
    )[:MAX_HISTORICAL_WORKOUTS]:

        activity_id = comparison[
            "candidate_activity_id"
        ]

        summary = summaries_by_id.get(
            activity_id, {}
        )

        historical_workouts.append(
            compact_historical_aerobic_workout(
                comparison,
                summary,
            )
        )

    primary_comparisons = []

    supporting_comparisons = []

    for workout in historical_workouts:

        item = {
            "activity_id": workout[
                "activity_id"
            ],

            "activity_name": workout[
                "activity_name"
            ],

            "start_date": workout[
                "start_date"
            ],

            "similarity_score": workout[
                "similarity_score"
            ],

            "limitations": workout[
                "limitations"
            ],

            **select_fields(
                workout["summary"],
                (
                    "matched_pairs_count",
                    "average_power_difference_watts",
                    "average_heart_rate_difference_bpm",
                    "average_efficiency_change_percent",
                    "average_drift_difference_pp",
                ),
            ),
        }

        if workout["weak_similarity"]:

            supporting_comparisons.append(
                item
            )

        else:

            primary_comparisons.append(
                item
            )

    progression = history.get(
        "within_workout_progression"
    ) or {}

    return {
        **compact_status(
            history.get("status")
        ),

        "summary": history.get(
            "summary", {}
        ),

        "primary_comparisons": primary_comparisons,

        "supporting_comparisons": supporting_comparisons,

        "historical_workouts": historical_workouts,

        "within_workout_progression": {
            "status": progression.get(
                "status"
            ),

            "summary": progression.get(
                "summary", {}
            ),

            "comparisons": [
                compact_aerobic_comparison(
                    comparison
                )

                for comparison in progression.get(
                    "comparisons", []
                )
            ],
        },

        "interpretation_notes": [
            (
                "При наличии primary_comparisons "
                "используй их числовые показатели "
                "в физиологическом сравнении"
            ),

            (
                "Не подменяй физиологическое "
                "сравнение структурным сходством"
            ),

            (
                "supporting_comparisons имеют "
                "низкий приоритет"
            ),

            (
                "Положительное изменение EF "
                "не доказывает улучшение формы"
            ),

            (
                "Все differences рассчитаны "
                "как новая тренировка минус "
                "историческая тренировка"
            ),
        ],
    }


def compact_target_analysis(target):
    status = target.get("status")

    summary = target.get("summary") or {}

    return {
        **compact_status(status),

        "summary": summary,

        "execution_quality": summary.get(
            "execution_quality_counts", {}
        ),

        "structural_matching": summary.get(
            "matching_status_counts", {}
        ),

        "target_efforts": target.get(
            "target_efforts", []
        )[:12],

        "omitted_target_efforts_count": max(
            0,
            len(
                target.get("target_efforts", [])
            ) - 12,
        ),

        "interpretation_notes": [
            (
                "execution_quality и "
                "structural_matching являются "
                "независимыми характеристиками"
            ),

            (
                "Не складывай количества "
                "из этих двух категорий"
            ),

            (
                "При оценке выполнения задания "
                "используй execution_quality"
            ),

            (
                "no_detected_match означает "
                "отсутствие структурного "
                "соответствия, а не пропуск "
                "интервала спортсменом"
            ),

            (
                "no_work_blocks означает "
                "отсутствие целевых интенсивных "
                "блоков, но не отсутствие "
                "аэробного задания"
            ),

            (
                "При unavailable нельзя "
                "утверждать, что запланированное "
                "задание успешно выполнено"
            ),
        ],
    }

def interval_pair_priority(pair, prefer_recovery=False):
    effort = pair.get("effort_comparison") or {}
    quality = effort.get("comparison_quality") or {}
    has_hr = quality.get("heart_rate_comparable") is True
    recovery = pair.get("recovery_comparison") or {}
    has_recovery = bool(recovery.get("comparable_checkpoints"))
    return (
        has_recovery if prefer_recovery else has_hr,
        has_hr,
        quality.get("quality") == "preliminary",
        has_recovery,
    )


def compact_interval_pair(pair):
    effort = pair.get("effort_comparison") or {}
    quality = effort.get("comparison_quality") or {}
    recovery = pair.get("recovery_comparison") or {}
    result = {
        **select_fields(pair, ("reference_effort_id", "candidate_effort_id", "pair_score")),
        **select_fields(effort, ("status", "comparison_duration_seconds")),
        "quality": select_fields(quality, (
            "quality", "heart_rate_comparable", "limitations", "power_difference_percent",
            "baseline_hr_difference_bpm", "previous_load_difference_kj",
        )),
        "differences": select_fields(effort.get("differences"), (
            "average_power_watts", "average_heart_rate_bpm",
        )),
        "recovery": {
            **select_fields(recovery, ("status", "comparable_checkpoints", "limitations", "error_type")),
            "comparable_by_second": {
                seconds: select_fields(checkpoint, (
                    "heart_rate_drop_difference_bpm", "recovery_power_difference_watts",
                    "comparison_quality", "limitations",
                ))
                for seconds, checkpoint in (recovery.get("checkpoints") or {}).items()
                if checkpoint.get("status") == "ok"
            },
        },
    }
    for side in ("reference", "candidate"):
        metrics = (effort.get(side) or {}).get("window_metrics")
        result[side] = select_fields(metrics, ("average_power", "complete_power", "complete_timing"))
    if quality.get("heart_rate_comparable") is True:
        result["aligned_heart_rate"] = select_fields(effort.get("aligned_heart_rate"), (
            "reference_average_hr", "candidate_average_hr", "coverage_ratio",
        ))
    return result


def compact_interval_workout(comparison):
    analysis = comparison.get("analysis") or {}
    summary = analysis.get("summary") or {}
    pairs = analysis.get("pairs") or []
    # Один пример для ЧСС и, если первый его не содержит, один для восстановления.
    ranked = sorted(pairs, key=interval_pair_priority, reverse=True)
    if ranked and not (ranked[0].get("recovery_comparison") or {}).get("comparable_checkpoints"):
        ranked[1:] = sorted(ranked[1:], key=lambda p: interval_pair_priority(p, True), reverse=True)
    examples = ranked[:MAX_INTERVAL_PAIR_EXAMPLES]
    recovery_reasons = set()
    for pair in pairs:
        recovery = pair.get("recovery_comparison") or {}
        recovery_reasons.update(recovery.get("limitations") or [])
        if recovery.get("error_type"):
            recovery_reasons.add(recovery["error_type"])
        for checkpoint in (recovery.get("checkpoints") or {}).values():
            recovery_reasons.update(checkpoint.get("limitations") or [])
    return {
        **select_fields(comparison, (
            "activity_id", "activity_name", "start_date", "similarity_score", "comparison_scope",
        )),
        **select_fields(analysis, (
            "status", "matched_pairs_count", "analyzed_pairs_count", "skipped_pairs_count",
            "reference_ignore_heart_rate", "candidate_ignore_heart_rate",
        )),
        "summary": select_fields(summary, (
            "heart_rate_comparable_pairs", "quality_distribution", "limitations_distribution",
            "power_difference_watts", "heart_rate_difference_bpm", "heart_rate_by_quality",
            "baseline_hr_difference_bpm", "previous_load_difference_kj", "recovery",
        )),
        "skipped_pair_reasons": dict(Counter(
            item["reason"] for item in (analysis.get("skipped_pairs") or []) if item.get("reason")
        )),
        "recovery_limitations": sorted(recovery_reasons),
        "pair_examples": [compact_interval_pair(pair) for pair in examples],
        "omitted_pair_examples_count": len(pairs) - len(examples),
    }


def compact_interval_analysis(interval):
    status = interval.get("status")

    if status == "not_implemented":

        status_info = compact_status(
            "not_applicable",

            explanation=(
                "Для выбранных аналогов "
                "используется аэробная ветка. "
                "Отдельное интервальное "
                "сравнение отсутствует"
            ),
        )

    else:

        status_info = compact_status(
            status
        )

    comparisons = interval.get("comparisons") or []
    skipped_reasons = Counter(
        item["reason"] for item in (interval.get("skipped_workouts") or []) if item.get("reason")
    )
    aerobic_candidates = skipped_reasons.pop("aerobic_comparison_not_implemented", 0)
    if aerobic_candidates:
        skipped_reasons["aerobic_segment_candidates"] += aerobic_candidates
    return {
        **status_info,

        "summary": select_fields(
            interval,

            (
                "compared_workouts_count",
                "skipped_workouts_count",
                "total_matched_pairs",
                "total_analyzed_pairs",
                "heart_rate_comparable_pairs",
                "recovery_comparable_checkpoints",
            ),
        ),

        "comparisons": [
            compact_interval_workout(workout) for workout in comparisons[:MAX_HISTORICAL_WORKOUTS]
        ],
        "omitted_comparisons_count": max(0, len(comparisons) - MAX_HISTORICAL_WORKOUTS),
        "skipped_workout_reasons": dict(skipped_reasons),

        "interpretation_notes": [
            "Сводка охватывает все проанализированные пары. Примеры отобраны по "
            "сопоставимости ЧСС и восстановления. Разницы — текущая тренировка минус аналог.",
            (
                "Ноль сопоставимых контрольных "
                "точек восстановления означает "
                "отсутствие пригодных сравнений, "
                "а не отсутствие восстановления"
            ),
        ],
    }


def compact_structural_analysis(structural):
    """
    Формирует компактное описание
    структуры выполненной тренировки.

    Не передаёт полные вложенные
    результаты структурного сравнения.
    """
    signature = structural.get(
        "latest_signature"
    ) or {}

    effort_structure = signature.get(
        "effort_structure"
    ) or {}

    root_efforts = effort_structure.get(
        "root_efforts", []
    )

    effort_fields = (
        "effort_id",
        "duration_seconds",
        "average_power",
        "ftp_percent",
        "power_category",
        "duration_category",
        "average_heart_rate",
        "max_heart_rate",
        "heart_rate_coverage_ratio",
        "average_cadence",
    )

    compact_efforts = [
        select_fields(effort, effort_fields)

        for effort in root_efforts
    ]

    similar_workouts = []
    for workout in structural.get("similar_workouts", [])[:MAX_HISTORICAL_WORKOUTS]:
        item = select_fields(workout, (
            "activity_id", "activity_name", "start_date", "similarity_score",
            "similarity_level", "comparison_scope",
        ))
        for source, destination in (
            ("candidate_activity_id", "activity_id"), ("candidate_activity_name", "activity_name"),
            ("candidate_start_date", "start_date"), ("score", "similarity_score"),
        ):
            if source in workout:
                item[destination] = workout[source]
        similar_workouts.append(item)

    return {
        **compact_status(
            signature.get("status")
        ),

        "comparison_family": structural.get(
            "latest_comparison_family"
        ),

        "load_profile": signature.get(
            "load_profile"
        ),

        "effort_structure": {
            **select_fields(
                effort_structure,
                (
                    "structure_type",
                    "root_efforts_count",
                    "nested_efforts_count",
                    "unique_work_seconds",
                    "work_fraction",
                    "root_effort_summary",
                    "category_summary",
                ),
            ),

            "root_efforts": compact_efforts[:12],

            "omitted_root_efforts_count": max(
                0,
                len(compact_efforts) - 12,
            ),
        },

        "similar_workouts_found": structural.get(
            "similar_workouts_found"
        ),

        "similar_workouts": similar_workouts,

        "signature_statistics": structural.get(
            "signature_statistics"
        ),

        "interpretation_notes": [
            (
                "Структурное сходство характеризует "
                "похожесть нагрузки, а не физиологии"
            ),

            (
                "Отдельные распознанные усилия "
                "не обязательно являются "
                "запланированными интервалами"
            ),

            (
                "Список усилий ограничен "
                "первыми 12 элементами"
            ),

            (
                "Для гонок распознанная структура "
                "не доказывает наличие "
                "заранее заданного плана"
            ),
        ],
    }


def normalize_completeness(completeness):
    result = dict(
        completeness or {}
    )

    if result.get(
        "interval_analysis_status"
    ) == "not_implemented":

        result[
            "interval_analysis_status"
        ] = "not_applicable"

    return result


def build_workout_llm_context(unified_result):
    """
    Подготавливает ограниченный контекст
    для интерпретации тренировки моделью.

    Поддерживает результат:
    - analyze_latest_workout_unified();
    - analyze_registered_athlete_workout_unified().

    Не передаёт исходные FIT-записи.
    """
    if not isinstance(unified_result, dict):
        raise ValueError(
            "unified_result должен быть словарём"
        )

    if "analysis" in unified_result:

        analysis = unified_result.get(
            "analysis"
        )

    else:

        analysis = unified_result

    if not isinstance(analysis, dict):

        return {
            "status": compact_status(
                unified_result.get("status")
            ),

            "report_available": False,

            "reason": unified_result.get(
                "reason"
            ),

            "fitness_change": None,
        }

    structural = analysis.get(
        "structural_analysis"
    ) or {}

    interval = analysis.get(
        "interval_analysis"
    ) or {}

    target = analysis.get(
        "target_analysis"
    ) or {}

    aerobic = analysis.get(
        "aerobic_analysis"
    ) or {}

    aerobic_history = analysis.get(
        "aerobic_history"
    ) or {}

    completeness = normalize_completeness(
        analysis.get(
            "analysis_completeness"
        )
    )

    report_available = (
        analysis.get("status")
        in {"ok", "partial"}
    )

    return {
        "context_version": "workout_llm_v1",

        "status": compact_status(
            analysis.get("status")
        ),

        "report_available": report_available,

        "reason": analysis.get("reason"),

        "workout": analysis.get(
            "latest_workout"
        ),

        "ftp_info": analysis.get(
            "ftp_info"
        ),

        "conditions": select_fields(
            analysis.get("conditions"),

            (
                "environment",
                "average_temperature",
                "average_weather_temperature",
                "power_meter",
                "ignore_power",
                "ignore_heart_rate",
                "rpe",
            ),
        ),

        "comparison_period_days": analysis.get(
            "comparison_period_days"
        ),

        "structural": compact_structural_analysis(
            structural
        ),

        "intervals": compact_interval_analysis(
            interval
        ),

        "target": compact_target_analysis(
            target
        ),

        "aerobic": compact_aerobic_analysis(
            aerobic
        ),

        "aerobic_history": compact_aerobic_history(
            aerobic_history
        ),

        "completeness": completeness,

        "history_statistics": select_fields(
            analysis.get("history_statistics"),

            (
                "eligible_history_workouts",
                "history_workouts_with_fit",
                "missing_fit_count",
                "history_coverage_complete",
                "aerobic_history_requested",
                "aerobic_history_processed",
            ),
        ),

        "limitations": analysis.get(
            "limitations", []
        ),

        "fitness_change": None,

        "interpretation_rules": [
            "Все числовые показатели рассчитаны Python",

            "Не пересчитывать показатели самостоятельно",

            "None и null означают отсутствие значения",

            "Не интерпретировать null как ноль",

            "Не считать количество пар количеством независимых тренировок",

            "Не называть сравнение отдельных сегментов непрерывным дрейфом",

            "Учитывать качество и ограничения каждого сравнения",

            "Не считать изменение ЧСС или EF доказанным изменением формы",

            "Отрицательный дрейф сам по себе не доказывает улучшение формы",

            "Исторические аналоги с низким сходством использовать только как дополнительный контекст",

            "Не выдумывать температуру, питание, гидратацию и источник мощности",

            "Отсутствие аэробных сегментов не означает отсутствие аэробной нагрузки",
        ],
    }

def interpret_aerobic_drift(drift):
    """
    Интерпретирует направление аэробного дрейфа
    согласно используемой в проекте формуле.

    Не оценивает изменение физической формы.
    """
    drift = drift or {}

    status = drift.get("status")

    value = drift.get("drift_percent")

    result = {
        "available": False,
        "direction": None,
        "explanation": (
            "Аэробный дрейф не рассчитан"
        ),
        "fitness_change": None,
    }

    if status not in {"ok", "partial"}:
        return result

    if not is_valid_number(value):
        return result

    if value < 0:
        direction = "efficiency_increased"

        explanation = (
            "EF во второй половине сегмента выше, "
            "чем в первой. Отрицательный дрейф "
            "означает увеличение отношения "
            "мощности к ЧСС, а не снижение "
            "эффективности."
        )

    elif value > 0:
        direction = "efficiency_decreased"

        explanation = (
            "EF во второй половине сегмента ниже, "
            "чем в первой. Положительный дрейф "
            "означает снижение отношения "
            "мощности к ЧСС."
        )

    else:
        direction = "efficiency_unchanged"

        explanation = (
            "Рассчитанное изменение EF между "
            "половинами сегмента равно нулю "
            "с учётом точности округления."
        )

    return {
        **result,

        "available": True,

        "direction": direction,

        "explanation": explanation,

        "measurement_status": status,

        "limitation": (
            "Направление дрейфа не является "
            "доказательством изменения "
            "физической формы"
        ),
    }
