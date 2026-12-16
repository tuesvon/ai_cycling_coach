from collections import Counter
import math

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
        "analysis_start": segment.get("analysis_start"),
        "analysis_end": segment.get("analysis_end"),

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
                    "paired_half_power_difference_percent",
                    "excluded_middle_seconds",
                    "reasons",
                ),
            ),

            "first_half": select_fields(
                drift.get("first_half"),
                (
                    "status",
                    "paired_coverage_ratio",
                    "paired_seconds",
                    "expected_seconds",
                    "average_paired_power",
                    "average_paired_heart_rate",
                    "efficiency_factor",
                ),
            ),

            "second_half": select_fields(
                drift.get("second_half"),
                (
                    "status",
                    "paired_coverage_ratio",
                    "paired_seconds",
                    "expected_seconds",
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
        "drift_status",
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
    """
    Формирует компактное описание исторического
    аэробного сравнения.

    Сохраняет агрегированные показатели всех пар,
    но ограничивает количество подробных примеров.
    """
    comparison_summary = comparison.get("summary") or {}
    similarity = comparison_summary.get(
        "average_similarity_score"
    )

    source_pairs = comparison.get("pairs") or []

    limitations = set()
    blockers = set()

    pairs = []

    for pair in source_pairs:
        details = compact_aerobic_comparison(
            pair["comparison"]
        )

        quality = details.get("quality") or {}

        limitations.update(
            quality.get("limitations") or []
        )

        blockers.update(
            quality.get("blockers") or []
        )

        pairs.append({
            "similarity_score": (
                pair.get("similarity") or {}
            ).get("score"),

            **details,
        })

    def pair_priority(pair):
        quality = pair.get("quality") or {}
        score = pair.get("similarity_score")

        return (
            quality.get("heart_rate_comparable") is True,
            pair.get("drift_comparable") is True,
            quality.get("quality") == "preliminary",
            score if is_valid_number(score) else -1,
        )

    ranked_pairs = sorted(
        pairs,
        key=pair_priority,
        reverse=True,
    )

    examples = ranked_pairs[:2]

    weak_similarity = (
        not is_valid_number(similarity)
        or similarity < LOW_SIMILARITY_THRESHOLD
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

        "status": comparison.get("status"),

        "similarity_score": similarity,

        "weak_similarity": weak_similarity,

        "interpretation_priority": (
            "supporting_context_only"
            if weak_similarity
            else "primary_comparison"
        ),

        **select_fields(
            summary,
            (
                "matched_pairs_count",
                "average_power_difference_watts",
                "average_heart_rate_difference_bpm",
                "average_efficiency_change_percent",
                "average_drift_difference_pp",
            ),
        ),

        "comparison_statistics": select_fields(
            comparison_summary,
            (
                "reference_segments_count",
                "candidate_segments_count",
                "matched_pairs_count",
                "reference_coverage_ratio",
                "candidate_coverage_ratio",
                "drift_comparable_pairs_count",
                "comparison_quality_counts",
                "blocker_counts",
            ),
        ),

        "limitations": sorted(limitations),

        "blockers": sorted(blockers),

        "pairs": examples,

        "omitted_pair_examples_count": (
            len(pairs) - len(examples)
        ),
    }


def compact_aerobic_history(history):
    """
    Формирует аэробную историю без дублирования
    исторических сравнений.

    Агрегированные показатели сохраняются
    независимо от количества подробных примеров.
    """
    summaries_by_id = {
        summary["activity_id"]: summary
        for summary in (
            history.get("historical_workout_summaries")
            or []
        )
    }

    source_comparisons = (
        history.get("historical_comparisons") or []
    )

    primary_comparisons = []
    supporting_comparisons = []

    for comparison in source_comparisons[
        :MAX_HISTORICAL_WORKOUTS
    ]:
        activity_id = comparison[
            "candidate_activity_id"
        ]

        summary = summaries_by_id.get(
            activity_id,
            {},
        )

        compact = compact_historical_aerobic_workout(
            comparison,
            summary,
        )

        if compact["weak_similarity"]:
            supporting_comparisons.append(
                compact
            )
        else:
            primary_comparisons.append(
                compact
            )

    progression = (
        history.get("within_workout_progression")
        or {}
    )

    progression_comparisons = (
        progression.get("comparisons") or []
    )

    compact_progression = [
        compact_aerobic_comparison(comparison)
        for comparison in progression_comparisons
    ]

    progression_limitations = set()
    progression_blockers = set()

    for comparison in compact_progression:
        quality = comparison.get("quality") or {}

        progression_limitations.update(
            quality.get("limitations") or []
        )

        progression_blockers.update(
            quality.get("blockers") or []
        )

    # Сохраняем раннее и последнее сравнения,
    # чтобы не потерять временную последовательность.
    if len(compact_progression) <= 2:
        progression_examples = compact_progression
    else:
        progression_examples = [
            compact_progression[0],
            compact_progression[-1],
        ]

    return {
        **compact_status(
            history.get("status")
        ),

        "summary": history.get(
            "summary", {}
        ),

        "primary_comparisons": primary_comparisons,

        "supporting_comparisons": (
            supporting_comparisons
        ),

        "omitted_comparisons_count": max(
            0,
            len(source_comparisons)
            - MAX_HISTORICAL_WORKOUTS,
        ),

        "within_workout_progression": {
            "status": progression.get("status"),

            "baseline_segment_id": progression.get(
                "baseline_segment_id"
            ),

            "summary": progression.get(
                "summary", {}
            ),

            "comparisons": progression_examples,

            "omitted_comparison_examples_count": (
                len(compact_progression)
                - len(progression_examples)
            ),

            "limitations": sorted(
                progression_limitations
            ),

            "blockers": sorted(
                progression_blockers
            ),
        },

        "interpretation_notes": [
            (
                "Агрегированные показатели охватывают "
                "все сопоставленные пары"
            ),
            (
                "Подробные пары являются примерами, "
                "а не полной выборкой"
            ),
            (
                "Внутри тренировки сравниваются "
                "ранний и последующие сегменты"
            ),
        ],
    }


def compact_target_analysis(target):
    """
    Формирует компактную аналитику выполнения
    целевого задания.

    Качество исполнения и структурное
    соответствие сохраняются независимо.
    """
    status = target.get("status")

    summary = target.get("summary") or {}

    efforts = target.get("target_efforts") or []

    return {
        **compact_status(status),

        "summary": select_fields(
            summary,
            (
                "target_efforts_count",
                "matched_efforts_count",
                "unmatched_efforts_count",
                "strong_matches_count",
                "average_start_difference_seconds",
                "average_end_difference_seconds",
            ),
        ),

        "execution_quality": summary.get(
            "execution_quality_counts", {}
        ),

        "structural_matching": summary.get(
            "matching_status_counts", {}
        ),

        "target_efforts": [
            compact_target_effort(effort)
            for effort in efforts[:12]
        ],

        "omitted_target_efforts_count": max(
            0,
            len(efforts) - 12,
        ),

        "interpretation_notes": [
            (
                "Сводные показатели рассчитаны "
                "по всем целевым усилиям"
            ),
            (
                "Подробное описание ограничено "
                "первыми 12 усилиями"
            ),
            (
                "Физиологическое окно соответствует "
                "полному целевому блоку, а не "
                "автоматически распознанному усилию"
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


def compact_variable_aerobic_analysis(analysis):
    """19.7: bounded summaries only; never forward FIT samples or internal windows."""
    from copy import deepcopy
    if not isinstance(analysis, dict) or analysis.get("method") != "variable_aerobic_windows_v1":
        return {}
    def fields(data, keys):
        return deepcopy(select_fields(data, keys.split()))
    def rows(data, key):
        value = data.get(key, []) if isinstance(data, dict) else []
        return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []
    comparison_fields = (
        "status matched_pairs_count minimum_pairs_count cadence_comparable_pairs_count "
        "mean_power_difference_watts mean_absolute_power_difference_watts mean_heart_rate_difference_bpm mean_window_efficiency_change_percent "
        "mean_previous_power_difference_watts mean_accumulated_work_difference_kj mean_cadence_difference_rpm "
        "limitations blockers comparison_policy observed_prefix_pairs_count"
    )
    bursts = analysis.get("bursts") or {}
    return {
        **fields(analysis, "status method limitations"),
        "diagnostics": fields(analysis.get("diagnostics"),
            "raw_records_count indexed_records_count aligned_seconds_count dropped_records_count "
            "unaligned_records_count observed_span_seconds missing_timestamp_seconds power_seconds "
            "missing_power_seconds heart_rate_seconds cadence_seconds power_coverage_ratio "
            "heart_rate_coverage_ratio cadence_coverage_ratio"),
        "summary": fields(analysis.get("summary"),
            "average_power_watts normalized_power_watts np_ap_percent mechanical_work_kj power_cv_percent "
            "coasting_seconds coasting_ratio below_aerobic_seconds aerobic_range_seconds above_aerobic_seconds "
            "above_aerobic_runs_count short_above_aerobic_runs_count high_intensity_seconds"),
        "bursts": {**fields(bursts, "high_intensity_runs_count short_bursts_count sustained_efforts_count "
            "isolated_high_power_runs_count unbounded_effort_runs_count omitted_short_examples_count"),
            "examples": [{**fields(row, "start_offset_seconds duration_seconds average_power_watts peak_power_watts "
                "previous_power_watts since_previous_short_seconds heart_rate_before_bpm heart_rate_during_bpm"),
                "checkpoints": [fields(c, "seconds_after power_watts heart_rate_bpm") for c in rows(row, "checkpoints")]}
                for row in rows(bursts, "examples")]},
        "windows_summary": fields(analysis.get("windows_summary"), "status window_seconds previous_seconds "
            "eligible_power_windows_count physiology_windows_count eligible_power_seconds paired_seconds "
            "eligible_pair_coverage_ratio average_paired_power_watts average_heart_rate_bpm paired_power_to_hr_ratio rejected_window_counts window_mode strict_physiology_windows_count"),
        "within_workout": fields(analysis.get("within_workout"), comparison_fields+" early_windows_count late_windows_count"),
        "history_summary": fields(analysis.get("history_summary"), "period_days candidate_workouts_count compared_workouts_count "
            "blocked_workouts_count insufficient_workouts_count comparable_workouts_count returned_workouts_count "
            "omitted_workouts_count skipped_reason_counts"),
        "history": [fields(row, comparison_fields+" activity_id start_date candidate_ftp ftp_source reference_windows_count "
            "candidate_windows_count") for row in rows(analysis, "history")],
    }


def build_workout_llm_context(unified_result):
    """
    Подготавливает компактный контекст
    для интерпретации тренировки моделью.

    Не передаёт исходные FIT-записи
    и не изменяет аналитические результаты.
    """
    if not isinstance(unified_result, dict):
        raise ValueError(
            "unified_result должен быть словарём"
        )

    if "analysis" in unified_result:
        analysis = unified_result.get("analysis")
    else:
        analysis = unified_result

    if not isinstance(analysis, dict):
        return {
            "status": compact_status(
                unified_result.get("status")
            ),

            "report_available": False,

            "reason": unified_result.get("reason"),

            "fitness_change": None,
        }

    structural = (
        analysis.get("structural_analysis") or {}
    )

    interval = (
        analysis.get("interval_analysis") or {}
    )

    target = (
        analysis.get("target_analysis") or {}
    )

    aerobic = (
        analysis.get("aerobic_analysis") or {}
    )

    aerobic_history = (
        analysis.get("aerobic_history") or {}
    )

    completeness = normalize_completeness(
        analysis.get("analysis_completeness")
    )

    report_available = (
        analysis.get("status")
        in {"ok", "partial"}
    )

    return {
        "context_version": "workout_llm_v2",

        "status": compact_status(
            analysis.get("status")
        ),

        "report_available": report_available,

        "reason": analysis.get("reason"),

        "workout": analysis.get("latest_workout"),

        "ftp_info": analysis.get("ftp_info"),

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

        **({"variable_aerobic": compact_variable_aerobic_analysis(analysis["variable_aerobic_analysis"])}
           if isinstance(analysis.get("variable_aerobic_analysis"), dict)
           and analysis["variable_aerobic_analysis"].get("method") == "variable_aerobic_windows_v1" else {}),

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
    }


def interpret_aerobic_drift(drift):
    """Интерпретирует рассчитанный дрейф одного сегмента, не форму."""
    drift = drift if isinstance(drift, dict) else {}
    status = drift.get("status")
    value = drift.get("drift_percent")
    limitation = (
        "Вывод относится только к данному сегменту; "
        "не доказывает изменение физической формы и не описывает всю тренировку."
    )
    result = {
        "available": False,
        "direction": None,
        "drift_sign": "unavailable",
        "scope": "segment",
        "measurement_status": status,
        "explanation": "Аэробный дрейф не рассчитан или недоступен для интерпретации.",
        "limitation": limitation,
        "fitness_change": None,
    }
    if (status not in {"ok", "partial"} or isinstance(value, bool)
            or not is_valid_number(value) or not math.isfinite(value)):
        return result
    if value < 0:
        sign, direction = "negative", "efficiency_increased"
        explanation = "Отрицательный аэробный дрейф: EF во второй половине сегмента выше."
    elif value > 0:
        sign, direction = "positive", "efficiency_decreased"
        explanation = "Положительный аэробный дрейф: EF во второй половине сегмента ниже."
    else:
        sign, direction = "zero", "efficiency_unchanged"
        explanation = "Нулевой аэробный дрейф: изменение EF не выявлено с точностью округления."
    if status == "partial":
        limitation += " Покрытие парных измерений неполное; физиологический вывод ограничен."
    return {**result, "available": True, "direction": direction,
            "drift_sign": sign, "explanation": explanation, "limitation": limitation}


def compact_target_effort(effort):
    """
    Сохраняет необходимые показатели выполнения
    целевого усилия без передачи полной
    вложенной аналитики.
    """
    execution = effort.get("execution") or {}

    physiological_window = (
        effort.get("physiological_window") or {}
    )

    metrics = (
        physiological_window.get("window_metrics")
        or {}
    )

    execution_quality = (
        effort.get("execution_quality") or {}
    )

    actual_match = effort.get(
        "actual_effort_match"
    )

    return {
        **select_fields(
            effort,
            (
                "target_block_id",
                "start",
                "end",
                "target_power",
                "target_duration_seconds",
                "intensity_category",
                "matching_status",
            ),
        ),

        "execution": select_fields(
            execution,
            (
                "status",
                "positive_target_seconds",
                "compared_seconds",
                "comparison_coverage_ratio",
                "average_actual_power",
                "average_target_power",
                "average_signed_difference_watts",
                "mean_absolute_error_watts",
                "mean_absolute_relative_error_percent",
                "execution_ratio_percent",
                "within_target_percent",
                "zero_power_with_target_seconds",
                "actual_work_kj",
                "target_work_kj",
            ),
        ),

        "execution_quality": select_fields(
            execution_quality,
            (
                "status",
                "limitations",
            ),
        ),

        "physiological_window": {
            **select_fields(
                physiological_window,
                (
                    "status",
                    "comparison_seconds",
                    "limitations",
                ),
            ),

            "window_metrics": select_fields(
                metrics,
                (
                    "average_power",
                    "max_power",
                    "average_heart_rate",
                    "max_heart_rate",
                    "average_cadence",
                    "heart_rate_coverage_ratio",
                    "power_coverage_ratio",
                    "complete_power",
                    "complete_timing",
                    "work_kj",
                ),
            ),
        },

        "actual_effort_match": (
            select_fields(
                actual_match,
                (
                    "actual_effort_id",
                    "actual_effort_average_power",
                    "actual_duration_seconds",
                    "overlap_seconds",
                    "target_coverage_ratio",
                    "actual_coverage_ratio",
                    "start_difference_seconds",
                    "end_difference_seconds",
                    "power_difference_percent",
                    "score",
                    "match_quality",
                    "limitations",
                ),
            )
            if actual_match is not None
            else None
        ),
    }