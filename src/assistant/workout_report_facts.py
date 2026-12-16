"""Versioned facts from a compact workout_llm_v2 snapshot. No I/O or model calls."""

import math
from copy import deepcopy
from dataclasses import dataclass, replace


SCHEMA_VERSION = "workout_report_facts_v1"
_POWER = "/structural/load_profile/average_power"
_FTP = "/ftp_info/ftp"
_DERIVED = "/derived/workout/average_power_ftp_percent"
_HISTORY = "current_minus_historical"
_PROGRESSION = "later_minus_baseline"
_RECOVERY_LIMIT = "checkpoint_count_describes_comparability_only"
_STRUCTURAL_LIMIT = "structural_similarity_only"


def _pointer(path, key):
    token = str(key).replace("~", "~0").replace("/", "~1")
    return f"{path}/{token}"


def _strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _valid(value, kind):
    if kind == "text":
        return isinstance(value, str)
    if kind == "flag":
        return type(value) is bool
    if kind == "label_or_flag":
        return isinstance(value, (str, bool))
    if kind == "labels":
        return _strings(value)
    if kind == "count":
        return type(value) is int and value >= 0
    return _number(value)


# These fields are offsets/deltas even when their unit is normally nonnegative.
# Other signed comparison values carry explicit direction metadata.
_SIGNED_FIELDS = frozenset({
    "average_start_difference_seconds", "average_end_difference_seconds",
    "start_difference_seconds", "end_difference_seconds",
    "average_signed_difference_watts", "heart_rate_difference_bpm",
    "cadence_difference_rpm",
})
_NONNEGATIVE_PERCENT_FIELDS = frozenset({
    "average_power_ftp_percent", "ftp_percent", "average_ftp_percent", "np_ap_percent",
    "power_cv_percent", "mean_absolute_relative_error_percent",
    "execution_ratio_percent", "within_target_percent", "duration_difference_percent",
    "half_power_difference_percent", "paired_half_power_difference_percent",
    "previous_work_difference_percent", "accumulated_work_difference_percent",
})
_ABSOLUTE_UNITS = frozenset({
    "watt", "bpm", "rpm", "kilojoule", "watt_per_bpm", "second", "minute", "day",
})


def _range_error(path, key, kind, value, metadata):
    """Check only established physical/contract bounds, never arbitrary ceilings.

    This is called after type/finite-number validation. Signed differences,
    temperatures and unrestricted relative changes are not absolute metrics.
    """
    if path == _FTP and value <= 0:
        return "nonpositive_ftp"
    if path == _POWER and value < 0:
        return "negative_average_power"
    if kind == "ratio":
        return None if 0 <= value <= 1 else "ratio_out_of_range"
    if kind == "rpe_0_10":
        return None if 0 <= value <= 10 else "rpe_out_of_range"
    if kind == "percent":
        if key == "within_target_percent" or (
            key == "percent" and "/power_zone_distribution/" in path
        ):
            return None if 0 <= value <= 100 else "bounded_percent_out_of_range"
        if key in _NONNEGATIVE_PERCENT_FIELDS and value < 0:
            return "negative_absolute_metric"
    if kind in _ABSOLUTE_UNITS and not metadata.get("direction") and key not in _SIGNED_FIELDS:
        if value < 0:
            return "negative_absolute_metric"
    return None


def _drift_is_usable(data, quality):
    """The numeric measurement and both declared availability sources must agree."""
    info = data.get("interpretation")
    info = info if isinstance(info, dict) else {}
    quality_flag = quality.get("drift_available")
    return (
        info.get("available") is True
        and (quality_flag is None or quality_flag is True)
        and data.get("status") in {"ok", "partial"}
        and _number(data.get("drift_percent"))
    )


def _drift_flag(node, key, usable):
    """Preserve a contradictory source flag for diagnostics, not report claims."""
    conflict = node.data.get(key) is True and not usable
    node.field(
        key, "flag", "power hr",
        invalid_reason="contradictory_drift_availability" if conflict else None,
        **({"source_value": True} if conflict else {}),
    )


@dataclass
class _Node:
    """Cursor over the source dict. Children inherit attribution and quality gates."""

    data: dict
    path: str
    facts: list
    meta: dict
    gates: dict

    def at(self, key):
        value = self.data.get(key)
        return replace(self, path=_pointer(self.path, key), data=value if isinstance(value, dict) else {})

    def rows(self, key):
        items = self.data.get(key)
        if isinstance(items, list):
            for index, row in enumerate(items):
                if isinstance(row, dict):
                    yield replace(self, path=_pointer(_pointer(self.path, key), index), data=row)

    def entries(self):
        for key in sorted(self.data, key=str):
            yield key, self.at(key)

    def tagged(self, **meta):
        return replace(self, meta={**self.meta, **meta})

    def identity(self, *keys):
        # IDs and dates are scalar labels in the compact context.
        return self.tagged(**{k: self.data.get(k) if isinstance(self.data.get(k), str) else None
                              for k in keys})

    def limited(self, *limits):
        collected = list(self.meta.get("limitations", ()))
        for group in limits:
            if isinstance(group, str):
                group = [group]
            if _strings(group):
                collected.extend(group)
        return self.tagged(limitations=list(dict.fromkeys(collected)))

    def gated(self, **gates):
        return replace(self, gates={**self.gates, **{k: v for k, v in gates.items() if v}})

    def field(self, key, kind, requires="", *, invalid_reason=None, **meta):
        if key not in self.data:
            return
        path = _pointer(self.path, key)
        value = self.data[key]
        reason = next((self.gates[ch] for ch in requires.split() if ch in self.gates), None)
        availability = "available"
        if reason:
            availability = "excluded" if reason in {"power_ignored", "heart_rate_ignored"} else "unavailable"
        elif value is None:
            availability, reason = "unavailable", "source_null"
        elif not _valid(value, kind):
            availability, reason = "invalid", "invalid_source_value"
        elif invalid_reason:
            availability, reason = "invalid", invalid_reason
        else:
            range_error = _range_error(path, key, kind, value, {**self.meta, **meta})
            if range_error:
                availability, reason = "invalid", range_error
        if availability != "available":
            value = None
        elif isinstance(value, list):
            value = list(value)
        unit = None if kind in {"text", "flag", "labels", "label_or_flag"} else kind
        self.facts.append({
            **deepcopy({**self.meta, **meta}), "fact_id": path, "source_paths": [path],
            "value": value, "unit": unit, "availability": availability, "reason": reason,
        })

    def fields(self, names, kind="text", requires=""):
        for name in names.split():
            self.field(name, kind, requires)

    def counts(self, key):
        node = self.at(key)
        for category in sorted(node.data):
            node.field(category, "count")


def _historical(row, scope):
    return row.identity("activity_id", "start_date").tagged(scope=scope)


def _status(node):
    node.fields("status explanation")


def _metrics(node):
    node.fields("average_power max_power", "watt", "power")
    node.fields("average_heart_rate max_heart_rate", "bpm", "hr")
    node.fields("average_cadence", "rpm")
    node.fields("work_kj", "kilojoule", "power")
    node.fields("heart_rate_coverage_ratio cadence_coverage_ratio power_coverage_ratio", "ratio")
    node.fields("complete_power complete_timing", "flag")


def _overview(root):
    root.fields("report_available", "flag")
    root.fields("reason")
    root.fields("limitations", "labels")
    root.fields("comparison_period_days", "day")
    _status(root.at("status"))
    workout = root.at("workout").tagged(scope="workout")
    workout.fields("id name start_date")
    ftp = root.at("ftp_info").tagged(scope="workout")
    ftp.fields("ftp", "watt")
    ftp.fields("source confidence")
    conditions = root.at("conditions").tagged(scope="conditions")
    conditions.fields("environment")
    conditions.fields("power_meter", "label_or_flag")
    conditions.fields("ignore_power ignore_heart_rate", "flag")
    conditions.fields("rpe", "rpe_0_10")
    conditions.fields("average_temperature average_weather_temperature", "celsius")
    completeness = root.at("completeness").tagged(scope="completeness")
    completeness.fields("structural_analysis_available heart_rate_ignored history_coverage_complete", "flag")
    completeness.fields("interval_analysis_status target_analysis_status aerobic_analysis_status aerobic_history_status")
    completeness.fields("aerobic_segments_count aerobic_heart_rate_segments_count aerobic_drift_segments_count "
                        "aerobic_comparable_workouts aerobic_matched_pairs_count aerobic_drift_comparable_pairs_count", "count")
    history = root.at("history_statistics").tagged(scope="history_coverage")
    history.fields("eligible_history_workouts history_workouts_with_fit missing_fit_count aerobic_history_processed", "count")
    history.fields("history_coverage_complete aerobic_history_requested", "flag")


def _structural(node):
    _status(node)
    node.fields("comparison_family")
    node.fields("similar_workouts_found", "count")
    profile = node.at("load_profile").tagged(scope="workout_load_profile")
    profile.fields("power_pattern dominant_power_zone", requires="power")
    profile.limited("duration_of_classified_power_records").fields("duration_seconds", "second")
    profile.fields("average_power", "watt", "power")
    profile.fields("power_cv_percent average_power_ftp_percent", "percent", "power")
    for _, zone in profile.at("power_zone_distribution").entries():
        zone.fields("seconds", "second", "power")
        zone.fields("percent", "percent", "power")
    node.at("signature_statistics").fields("selected_workouts created_signatures successful_signatures skipped_workouts", "count")
    structure = node.at("effort_structure")
    structure.fields("structure_type")
    structure.fields("root_efforts_count nested_efforts_count omitted_root_efforts_count", "count")
    structure.fields("unique_work_seconds", "second")
    structure.fields("work_fraction", "ratio")
    for row in structure.rows("root_efforts"):
        effort = row.identity("effort_id").tagged(scope="detected_effort")
        effort.fields("effort_id power_category duration_category")
        effort.fields("duration_seconds", "second")
        effort.fields("ftp_percent", "percent", "power")
        _metrics(effort)
    for group in ("root_effort_summary", "category_summary"):
        for _, summary in structure.at(group).entries():
            summary.fields("efforts_count root_efforts_count nested_efforts_count", "count")
            summary.fields("average_duration_seconds min_duration_seconds max_duration_seconds "
                           "unique_covered_seconds longest_effort_seconds", "second")
            summary.fields("average_effort_power", "watt", "power")
            summary.fields("average_ftp_percent", "percent", "power")
            summary.fields("effort_ids", "labels")
    for row in node.rows("similar_workouts"):
        historical = _historical(row, "structural_analogue").limited(_STRUCTURAL_LIMIT)
        historical.fields("activity_id activity_name start_date similarity_level comparison_scope")
        historical.fields("similarity_score", "score")


def _target(node):
    _status(node)
    node.fields("omitted_target_efforts_count", "count")
    summary = node.at("summary")
    summary.fields("target_efforts_count matched_efforts_count unmatched_efforts_count strong_matches_count", "count")
    summary.fields("average_start_difference_seconds average_end_difference_seconds", "second")
    node.tagged(scope="target_structural_matching").counts("structural_matching")
    node.tagged(scope="target_execution_quality").counts("execution_quality")
    for row in node.rows("target_efforts"):
        block = row.identity("target_block_id").tagged(scope="target_block")
        block.fields("target_block_id start end intensity_category matching_status")
        block.fields("target_power", "watt")
        block.fields("target_duration_seconds", "second")
        quality = block.at("execution_quality").tagged(scope="target_execution_quality")
        quality.fields("status")
        quality.fields("limitations", "labels")
        execution = block.at("execution").tagged(scope="target_execution").limited(quality.data.get("limitations"))
        execution.fields("status")
        execution.fields("positive_target_seconds compared_seconds zero_power_with_target_seconds", "second")
        execution.fields("comparison_coverage_ratio", "ratio")
        execution.fields("average_target_power", "watt")
        execution.fields("average_actual_power average_signed_difference_watts mean_absolute_error_watts", "watt", "power")
        execution.fields("mean_absolute_relative_error_percent execution_ratio_percent within_target_percent", "percent", "power")
        execution.fields("actual_work_kj", "kilojoule", "power")
        execution.fields("target_work_kj", "kilojoule")
        window = block.at("physiological_window").tagged(scope="target_physiological_window")
        window = window.limited(window.data.get("limitations"))
        window.fields("status")
        window.fields("limitations", "labels")
        window.fields("comparison_seconds", "second")
        _metrics(window.at("window_metrics"))
        if block.data.get("actual_effort_match") is None:
            block.tagged(scope="detected_effort_match").field("actual_effort_match", "text")
        else:
            match = block.at("actual_effort_match").identity("actual_effort_id").tagged(scope="detected_effort_match")
            match = match.limited(match.data.get("limitations"))
            match.fields("actual_effort_id match_quality")
            match.fields("limitations", "labels")
            match.fields("actual_effort_average_power", "watt", "power")
            match.fields("overlap_seconds actual_duration_seconds start_difference_seconds end_difference_seconds", "second")
            match.fields("target_coverage_ratio actual_coverage_ratio", "ratio")
            match.fields("power_difference_percent", "percent", "power")
            match.fields("score", "score")


def _aerobic(node):
    _status(node)
    summary = node.at("summary")
    summary.fields("detected_segments_count analyzed_segments_count heart_rate_segments_count drift_segments_count", "count")
    summary.fields("total_analyzed_seconds", "second")
    summary.fields("total_analyzed_minutes", "minute")
    summary.counts("analysis_status_counts")
    for row in node.rows("segments"):
        quality = row.at("quality")
        segment = row.identity("segment_id").tagged(scope="aerobic_segment").limited(quality.data.get("limitations"))
        segment.fields("segment_id analysis_start analysis_end")
        segment.fields("duration_minutes", "minute")
        segment.fields("target_power", "watt")
        _status(segment.at("status"))
        _metrics(segment.at("metrics"))
        quality = segment.at("quality")
        quality.fields("heart_rate_analysis_available complete_accumulated_load", "flag")
        _drift_flag(quality, "drift_available", _drift_is_usable(segment.at("drift").data, quality.data))
        quality.fields("limitations", "labels")
        efficiency = segment.at("efficiency")
        efficiency.fields("status method")
        efficiency.fields("paired_coverage_ratio", "ratio")
        efficiency.fields("average_paired_power", "watt", "power hr")
        efficiency.fields("average_paired_heart_rate", "bpm", "power hr")
        efficiency.gated(ef="efficiency_unavailable" if quality.data.get("heart_rate_analysis_available") is False
                         else None).fields("efficiency_factor", "watt_per_bpm", "power hr ef")
        _segment_drift(segment.at("drift"), quality.data)
        accumulated = segment.at("accumulated_load")
        accumulated.fields("status")
        accumulated.fields("elapsed_seconds_before_segment", "second")
        accumulated.fields("observed_high_intensity_seconds seconds_since_last_observed_high_intensity", "second", "power")
        accumulated.fields("total_work_kj observed_work_kj", "kilojoule", "power")
        accumulated.fields("power_coverage_ratio", "ratio")
        _metrics(segment.at("previous_load"))


def _segment_drift(drift, quality):
    info = drift.at("interpretation").data
    drift = drift.limited(info.get("limitation"), drift.data.get("reasons"))
    usable = _drift_is_usable(drift.data, quality)
    drift = drift.gated(drift=None if usable else "drift_unavailable")
    drift.fields("status method")
    drift.fields("reasons", "labels")
    drift.fields("drift_percent", "percent", "power hr drift")
    drift.fields("heart_rate_difference_bpm", "bpm", "hr")
    drift.fields("half_power_difference_percent", "percent", "power")
    drift.fields("paired_half_power_difference_percent", "percent", "power hr")
    drift.fields("excluded_middle_seconds", "second")
    interpretation = drift.at("interpretation")
    interpretation.fields("scope measurement_status limitation")
    _drift_flag(interpretation, "available", usable)
    interpretation.fields("direction", requires="power hr drift")
    # Keep the explicit unavailable sign and explanation, even when no value exists.
    interpretation.fields("drift_sign explanation", requires="power hr drift" if info.get("available") else "power hr")
    for half in ("first_half", "second_half"):
        part = drift.at(half).tagged(half=half)
        part.fields("status")
        part.fields("paired_coverage_ratio", "ratio")
        part.fields("paired_seconds expected_seconds", "second")
        part.fields("average_paired_power", "watt", "power hr")
        part.fields("average_paired_heart_rate", "bpm", "power hr")
        part.fields("efficiency_factor", "watt_per_bpm", "power hr")


def _aerobic_pair(pair, historical):
    ref = pair.at("reference").identity("segment_id")
    cand = pair.at("candidate").identity("segment_id")
    quality = pair.at("quality").data
    pair = pair.tagged(
        scope="historical_aerobic_pair" if historical else "within_workout_pair",
        reference_segment_id=ref.meta["segment_id"], candidate_segment_id=cand.meta["segment_id"],
    ).limited(quality.get("limitations"), quality.get("blockers"))
    pair.fields("status")
    pair.fields("similarity_score", "score")
    pair.fields("drift_comparable", "flag")
    for side in ("reference", "candidate"):
        profile = pair.at(side).identity("segment_id").tagged(side=side)
        if historical and side == "candidate":
            # Current-workout ignore flags apply to the current side and the delta.
            # The compact historical profile already contains the historical selection.
            profile = replace(profile, gates={})
        profile.fields("segment_id drift_status")
        profile.fields("duration_seconds elapsed_seconds", "second")
        profile.fields("average_power", "watt", "power")
        profile.fields("accumulated_work_kj previous_work_kj", "kilojoule", "power")
        profile.fields("paired_heart_rate", "bpm", "power hr")
        profile.fields("efficiency_factor", "watt_per_bpm", "power hr")
        profile.gated(drift="drift_unavailable" if profile.data.get("drift_status") not in {"ok", "partial"}
                      else None).fields("drift_percent", "percent", "power hr drift")
    assessment = pair.at("quality")
    assessment.fields("quality")
    assessment.fields("heart_rate_comparable", "flag")
    assessment.fields("blockers limitations", "labels")
    assessment.fields("cadence_difference_rpm", "rpm")
    assessment.fields("power_difference_percent previous_work_difference_percent accumulated_work_difference_percent",
                      "percent", "power")
    assessment.limited("symmetric_relative_difference").fields("duration_difference_percent", "percent")
    delta = pair.at("differences").tagged(direction=_HISTORY if historical else _PROGRESSION)
    delta = delta.gated(comparable="heart_rate_not_comparable" if quality.get("heart_rate_comparable") is not True else None,
                        drift="drift_not_comparable" if pair.data.get("drift_comparable") is not True else None)
    delta.fields("duration_seconds elapsed_seconds", "second")
    delta.fields("average_power_watts", "watt", "power")
    delta.fields("accumulated_work_kj", "kilojoule", "power")
    delta.fields("heart_rate_bpm", "bpm", "hr comparable")
    delta.fields("efficiency_factor", "watt_per_bpm", "power hr comparable")
    delta.fields("efficiency_change_percent", "percent", "power hr comparable")
    delta.fields("drift_difference_pp", "percentage_point", "power hr comparable drift")


def _aerobic_history(node):
    _status(node)
    node.fields("omitted_comparisons_count", "count")
    node.at("summary").fields("reference_segments_count selected_historical_workouts_count compared_workouts_count "
                              "comparable_workouts_found returned_workouts_count matched_pairs_count "
                              "unique_reference_segments_matched drift_comparable_pairs_count", "count")
    for group in ("primary_comparisons", "supporting_comparisons"):
        for row in node.rows(group):
            analogue = _historical(row, "historical_aerobic_aggregate").tagged(comparison_group=group)
            analogue = analogue.limited(row.data.get("limitations"), row.data.get("blockers"))
            if group == "supporting_comparisons":
                analogue = analogue.limited("supporting_context_only")
            analogue.fields("activity_id activity_name start_date status interpretation_priority")
            analogue.fields("weak_similarity", "flag")
            analogue.fields("similarity_score", "score")
            analogue.fields("matched_pairs_count omitted_pair_examples_count", "count")
            analogue.fields("blockers limitations", "labels")
            mean = analogue.tagged(direction=_HISTORY, statistic="mean")
            mean.fields("average_power_difference_watts", "watt", "power")
            mean.fields("average_heart_rate_difference_bpm", "bpm", "hr")
            mean.fields("average_efficiency_change_percent", "percent", "power hr")
            mean.fields("average_drift_difference_pp", "percentage_point", "power hr")
            stats = analogue.at("comparison_statistics")
            stats.fields("reference_segments_count candidate_segments_count matched_pairs_count drift_comparable_pairs_count", "count")
            stats.fields("reference_coverage_ratio candidate_coverage_ratio", "ratio")
            stats.counts("comparison_quality_counts")
            stats.counts("blocker_counts")
            for pair in analogue.rows("pairs"):
                _aerobic_pair(pair, historical=True)
    progression = node.at("within_workout_progression").tagged(scope="within_workout_progression")
    progression.fields("status baseline_segment_id")
    progression.fields("limitations blockers", "labels")
    progression.fields("omitted_comparison_examples_count", "count")
    summary = progression.at("summary")
    summary.fields("available_segments_count comparisons_count comparable_segments_count", "count")
    summary.counts("comparison_quality_counts")
    for pair in progression.rows("comparisons"):
        _aerobic_pair(pair, historical=False)


def _statistics(node, unit, requires):
    node.fields("count", "count")
    size = node.data.get("count")
    valid_size = _valid(size, "count")
    meta = {"sample_size": size if valid_size else None}
    if "count" in node.data:
        meta["sample_size_path"] = _pointer(node.path, "count")
    if valid_size and size == 0:
        node = node.gated(sample="empty_sample")
    for statistic in ("mean", "median", "minimum", "maximum"):
        node.field(statistic, unit, requires + " sample", direction=_HISTORY, statistic=statistic, **meta)


def _checkpoints(node):
    # The analytics core keys recovery checkpoints by decimal seconds.
    for seconds, checkpoint in node.entries():
        if str(seconds).isascii() and str(seconds).isdecimal():
            yield checkpoint.tagged(checkpoint_seconds=int(seconds))


def _interval_pair(row):
    pair = row.identity("reference_effort_id", "candidate_effort_id").tagged(scope="historical_interval_pair")
    quality = pair.at("quality")
    pair = pair.limited(quality.data.get("limitations"))
    pair.fields("reference_effort_id candidate_effort_id status")
    pair.fields("pair_score", "score")
    pair.fields("comparison_duration_seconds", "second")
    quality = pair.at("quality")
    quality.fields("quality")
    quality.fields("heart_rate_comparable", "flag")
    quality.fields("limitations", "labels")
    quality.fields("power_difference_percent", "percent", "power")
    quality.tagged(direction=_HISTORY).fields("baseline_hr_difference_bpm", "bpm", "hr")
    quality.tagged(direction=_HISTORY).fields("previous_load_difference_kj", "kilojoule", "power")
    comparable = None if quality.data.get("heart_rate_comparable") is True else "heart_rate_not_comparable"
    delta = pair.at("differences").tagged(direction=_HISTORY).gated(comparable=comparable)
    delta.fields("average_power_watts", "watt", "power")
    delta.fields("average_heart_rate_bpm", "bpm", "hr comparable")
    for side in ("reference", "candidate"):
        window = pair.at(side).tagged(side=side)
        if side == "candidate":
            window = replace(window, gates={})
        window.fields("average_power", "watt", "power")
        window.fields("complete_power complete_timing", "flag")
    aligned = pair.at("aligned_heart_rate").gated(comparable=comparable)
    aligned.fields("reference_average_hr candidate_average_hr", "bpm", "hr comparable")
    aligned.fields("coverage_ratio", "ratio")
    recovery = pair.at("recovery").tagged(scope="historical_pair_recovery")
    recovery = recovery.limited(_RECOVERY_LIMIT, recovery.data.get("limitations"))
    recovery.fields("status error_type")
    recovery.fields("comparable_checkpoints", "count")
    recovery.fields("limitations", "labels")
    for checkpoint in _checkpoints(recovery.at("comparable_by_second")):
        checkpoint = checkpoint.limited(checkpoint.data.get("limitations"))
        checkpoint.fields("comparison_quality")
        checkpoint.fields("limitations", "labels")
        delta = checkpoint.tagged(direction=_HISTORY)
        delta.fields("heart_rate_drop_difference_bpm", "bpm", "hr")
        delta.fields("recovery_power_difference_watts", "watt", "power")


def _intervals(node):
    _status(node)
    node.fields("omitted_comparisons_count", "count")
    node.counts("skipped_workout_reasons")
    summary = node.at("summary")
    summary.fields("compared_workouts_count skipped_workouts_count total_matched_pairs total_analyzed_pairs "
                   "heart_rate_comparable_pairs", "count")
    summary.limited(_RECOVERY_LIMIT).fields("recovery_comparable_checkpoints", "count")
    for row in node.rows("comparisons"):
        analogue = _historical(row, "historical_interval_aggregate")
        if any(row.data.get(k) is True for k in ("reference_ignore_heart_rate", "candidate_ignore_heart_rate")):
            analogue = analogue.gated(hr="heart_rate_ignored")
        analogue.fields("activity_id activity_name start_date comparison_scope status")
        analogue.fields("similarity_score", "score")
        analogue.fields("reference_ignore_heart_rate candidate_ignore_heart_rate", "flag")
        analogue.fields("matched_pairs_count analyzed_pairs_count skipped_pairs_count omitted_pair_examples_count", "count")
        analogue.fields("recovery_limitations", "labels")
        analogue.counts("skipped_pair_reasons")
        stats = analogue.at("summary")
        stats.fields("heart_rate_comparable_pairs", "count")
        stats.counts("quality_distribution")
        stats.counts("limitations_distribution")
        for name, unit, requires in (
            ("power_difference_watts", "watt", "power"),
            ("heart_rate_difference_bpm", "bpm", "hr"),
            ("baseline_hr_difference_bpm", "bpm", "hr"),
            ("previous_load_difference_kj", "kilojoule", "power"),
        ):
            _statistics(stats.at(name), unit, requires)
        for level in ("limited", "preliminary"):
            _statistics(stats.at("heart_rate_by_quality").at(level).tagged(comparison_quality=level), "bpm", "hr")
        for checkpoint in _checkpoints(stats.at("recovery")):
            checkpoint = checkpoint.limited(_RECOVERY_LIMIT, row.data.get("recovery_limitations"))
            _statistics(checkpoint.at("heart_rate_drop_difference_bpm"), "bpm", "hr")
            checkpoint.counts("quality_distribution")
        for pair in analogue.rows("pair_examples"):
            _interval_pair(pair)


def _relative_power(root):
    operands = {fact["fact_id"]: fact for fact in root.facts if fact["fact_id"] in {_POWER, _FTP}}
    fact = {
        "fact_id": _DERIVED, "scope": "workout_load_profile", "source_paths": [
            path for path in (_POWER, _FTP) if path in operands
        ], "unit": "percent", "formula": "100 * average_power / ftp",
        "availability": "available", "reason": None, "value": None,
        "limitations": list(root.meta.get("limitations", [])),
    }
    for path in (_POWER, _FTP):
        source = operands.get(path)
        if source is None:
            fact.update(availability="unavailable", reason=f"missing_operand:{path}")
            break
        if source["availability"] != "available":
            fact.update(availability=source["availability"], reason=f"{source['reason']}:{path}")
            break
    else:
        try:
            value = 100 * operands[_POWER]["value"] / operands[_FTP]["value"]
        except OverflowError:
            value = math.inf
        if math.isfinite(value):
            fact["value"] = value
        else:
            fact.update(availability="invalid", reason="nonfinite_result")
    root.facts.append(fact)


def _variable_comparison(node, direction):
    node.fields("status comparison_policy")
    if "observed_prefix_pairs_count" in node.data:
        node.fields("observed_prefix_pairs_count", "count", "power hr")
    node.fields("limitations blockers", "labels")
    node.fields("matched_pairs_count cadence_comparable_pairs_count early_windows_count late_windows_count "
                "reference_windows_count candidate_windows_count", "count", "power hr")
    node.fields("minimum_pairs_count", "count")
    count, minimum = node.data.get("matched_pairs_count"), node.data.get("minimum_pairs_count")
    valid = (node.data.get("status") == "partial" and type(count) is int and type(minimum) is int
             and count >= minimum >= 3 and not node.data.get("blockers"))
    delta = node.tagged(direction=direction, statistic="mean",
        sample_size=count if type(count) is int and count >= 0 else None,
        sample_size_path=_pointer(node.path, "matched_pairs_count"))
    for key, unit, sensors in (
        ("mean_power_difference_watts", "watt", "power hr"),
        ("mean_heart_rate_difference_bpm", "bpm", "power hr"),
        ("mean_window_efficiency_change_percent", "percent", "power hr"),
        ("mean_previous_power_difference_watts", "watt", "power hr"),
        ("mean_accumulated_work_difference_kj", "kilojoule", "power hr"),
        ("mean_cadence_difference_rpm", "rpm", "power hr"),
    ):
        delta.field(key, unit, sensors, invalid_reason=None if valid else "insufficient_variable_pairs")
    node.tagged(statistic="mean", sample_size=count if type(count) is int and count >= 0 else None,
        sample_size_path=_pointer(node.path, "matched_pairs_count")).field(
        "mean_absolute_power_difference_watts", "watt", "power hr",
        invalid_reason=None if valid else "insufficient_variable_pairs")


def _variable_aerobic(node):
    """19.7 evidence registry: independent from stable drift and existing history."""
    node = node.limited(node.data.get("limitations"))
    node.fields("status method")
    node.fields("limitations", "labels")
    diagnostics = node.at("diagnostics").tagged(scope="variable_fit_diagnostics")
    diagnostics.fields("raw_records_count indexed_records_count aligned_seconds_count dropped_records_count "
                       "unaligned_records_count", "count")
    diagnostics.fields("observed_span_seconds missing_timestamp_seconds cadence_seconds", "second")
    diagnostics.fields("power_seconds missing_power_seconds", "second", "power")
    diagnostics.fields("heart_rate_seconds", "second", "hr")
    diagnostics.fields("power_coverage_ratio", "ratio", "power")
    diagnostics.fields("heart_rate_coverage_ratio", "ratio", "hr")
    diagnostics.fields("cadence_coverage_ratio", "ratio")
    profile = node.at("summary").tagged(scope="variable_workload")
    profile.fields("average_power_watts normalized_power_watts", "watt", "power")
    profile.fields("np_ap_percent power_cv_percent", "percent", "power")
    profile.fields("mechanical_work_kj", "kilojoule", "power")
    profile.fields("coasting_seconds below_aerobic_seconds aerobic_range_seconds above_aerobic_seconds high_intensity_seconds", "second", "power")
    profile.fields("coasting_ratio", "ratio", "power")
    profile.fields("above_aerobic_runs_count short_above_aerobic_runs_count", "count", "power")
    bursts = node.at("bursts").tagged(scope="variable_burst_summary")
    bursts.fields("high_intensity_runs_count short_bursts_count sustained_efforts_count isolated_high_power_runs_count "
                  "unbounded_effort_runs_count omitted_short_examples_count", "count", "power")
    for row in bursts.rows("examples"):
        row = row.tagged(scope="variable_burst")
        row.fields("start_offset_seconds duration_seconds since_previous_short_seconds", "second", "power")
        row.fields("average_power_watts peak_power_watts previous_power_watts", "watt", "power")
        row.fields("heart_rate_before_bpm heart_rate_during_bpm", "bpm", "power hr")
        for checkpoint in row.rows("checkpoints"):
            checkpoint = checkpoint.tagged(scope="variable_burst_checkpoint", checkpoint_seconds=checkpoint.data.get("seconds_after"))
            checkpoint.fields("seconds_after", "second")
            checkpoint.fields("power_watts", "watt", "power")
            checkpoint.fields("heart_rate_bpm", "bpm", "power hr")
    windows = node.at("windows_summary").tagged(scope="variable_aerobic_window_summary")
    windows.fields("status")
    if "window_mode" in windows.data:
        windows.fields("window_mode")
        windows.fields("strict_physiology_windows_count", "count", "power hr")
    windows.fields("window_seconds previous_seconds", "second")
    windows.fields("eligible_power_windows_count", "count", "power")
    windows.fields("eligible_power_seconds", "second", "power")
    windows.fields("physiology_windows_count", "count", "power hr")
    windows.fields("paired_seconds", "second", "power hr")
    windows.fields("eligible_pair_coverage_ratio", "ratio", "power hr")
    count = windows.data.get("physiology_windows_count")
    valid = windows.data.get("status") == "partial" and type(count) is int and count > 0
    windows.field("average_paired_power_watts", "watt", "power hr", invalid_reason=None if valid else "no_eligible_variable_hr_windows")
    windows.field("average_heart_rate_bpm", "bpm", "power hr", invalid_reason=None if valid else "no_eligible_variable_hr_windows")
    windows.field("paired_power_to_hr_ratio", "watt_per_bpm", "power hr", invalid_reason=None if valid else "no_eligible_variable_hr_windows")
    windows.counts("rejected_window_counts")
    _variable_comparison(node.at("within_workout").tagged(scope="variable_within_workout"), _PROGRESSION)
    hs = node.at("history_summary").tagged(scope="variable_history_coverage")
    hs.fields("period_days", "day")
    hs.fields("candidate_workouts_count compared_workouts_count blocked_workouts_count insufficient_workouts_count "
              "comparable_workouts_count returned_workouts_count omitted_workouts_count", "count")
    hs.counts("skipped_reason_counts")
    for row in node.rows("history"):
        row = _historical(row, "variable_historical_window_comparison").limited(row.data.get("limitations"), row.data.get("blockers"))
        row.fields("activity_id start_date ftp_source")
        row.fields("candidate_ftp", "watt")
        _variable_comparison(row, _HISTORY)


def build_workout_report_facts(context: dict) -> dict:
    """Extract v1 facts. Direct fact IDs are JSON Pointers relative to this snapshot."""
    if not isinstance(context, dict):
        raise TypeError("context must be a dict from build_workout_llm_context()")
    version = context.get("context_version")
    if version != "workout_llm_v2" and not (version is None and context.get("report_available") is False):
        raise ValueError("Unsupported workout context version")
    if type(context.get("report_available")) is not bool:
        raise ValueError("report_available must be boolean")
    root = _Node(context, "", [], {"scope": "analysis"}, {})
    conditions = root.at("conditions").data
    ignored_power = conditions.get("ignore_power") is True or root.at("status").data.get("status") == "power_ignored"
    ignored_hr = conditions.get("ignore_heart_rate") is True or root.at("completeness").data.get("heart_rate_ignored") is True
    root = root.gated(power="power_ignored" if ignored_power else None, hr="heart_rate_ignored" if ignored_hr else None)
    root = root.limited(context.get("limitations"))
    _overview(root)
    if version is not None:
        _structural(root.at("structural").tagged(scope="structural"))
        _target(root.at("target").tagged(scope="target"))
        _aerobic(root.at("aerobic").tagged(scope="aerobic_analysis"))
        _aerobic_history(root.at("aerobic_history").tagged(scope="aerobic_history"))
        _intervals(root.at("intervals").tagged(scope="interval_analysis"))
        if root.at("variable_aerobic").data.get("method") == "variable_aerobic_windows_v1":
            _variable_aerobic(root.at("variable_aerobic").tagged(scope="variable_aerobic"))
        _relative_power(root)
    return {
        "schema_version": SCHEMA_VERSION, "source_context_version": version,
        "report_available": context["report_available"], "facts": root.facts,
    }
