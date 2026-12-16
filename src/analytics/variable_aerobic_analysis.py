"""19.7: descriptive variable-power analysis and conservative HR comparisons.

Uses the project's prepared one-second FIT records. No interpolation, ERG/terrain
inference, medical inference, classical drift calculation or fitness assessment.
All thresholds below are explicit provisional engineering rules for Alpha.
"""
from collections import Counter, deque
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from math import isfinite
from statistics import mean, pstdev

WINDOW_SECONDS = 120
PREVIOUS_SECONDS = 120
MIN_HR_COVERAGE = 0.90
MIN_BAND_SHARE = 0.70
AEROBIC_LOW = 0.55
AEROBIC_HIGH = 0.75
WIDE_LOW = 0.45
WIDE_HIGH = 0.85
HIGH_POWER = 0.95
MIN_BURST_SECONDS = 3
MAX_BURST_SECONDS = 60
MIN_COMPARE_PAIRS = 3
MAX_POWER_DIFFERENCE_WATTS = 5
MAX_PREVIOUS_POWER_DIFFERENCE_WATTS = 10
MAX_CV_DIFFERENCE_PP = 10
MAX_BAND_SHARE_DIFFERENCE = 0.10
MAX_CADENCE_DIFFERENCE_RPM = 7
MAX_HISTORICAL_ELAPSED_DIFFERENCE_SECONDS = 300
MAX_HISTORICAL_WORK_DIFFERENCE_RATIO = 0.20
MAX_TEMPERATURE_DIFFERENCE_C = 5
MAX_HISTORY_EXAMPLES = 3
MAX_BURST_EXAMPLES = 3
METHOD = "variable_aerobic_windows_v1"
STRICT_MODE = "strict_fixed"
MIXED_MODE = "mixed_sliding_v1"
BAND_POLICY = "band_load_v1"
MIN_PREFIX_COVERAGE = 0.99
MAX_PREFIX_GAP_SECONDS = 30
SLIDE_SECONDS = 15
MAX_HIGH_SECONDS = 24
MAX_HIGH_EXCESS_FTP_SECONDS = 8.0
MAX_HIGH_RUN_SECONDS = 20
MAX_MIXED_CV = 45.0
MAX_PROFILE_SHARE_DIFF = 0.15
MAX_HIGH_SECONDS_DIFF = 6
MAX_EXCESS_DIFF = 3.0
MAX_RECENT_POWER_DIFF = 12.0


def _mixed_profile(values, ftp):
    n = len(values)
    high = [p >= HIGH_POWER*ftp for p in values]
    run = longest = 0
    for flag in high:
        run = run + 1 if flag else 0
        longest = max(longest, run)
    return {"high_seconds": sum(high), "high_run_seconds": longest,
            "high_excess": sum(max(0, p/ftp-HIGH_POWER) for p in values),
            "shares": tuple(sum(lo <= p/ftp < hi for p in values)/n for lo,hi in
                            ((0,.45),(.45,.55),(.55,.75),(.75,.95),(.95,float('inf')))),
            "recent_power": mean(values[-30:]), "recent60_power": mean(values[-60:]),
            "cv": 100*pstdev(values)/mean(values) if mean(values) else 0.0}


def _mixed_allowed(profile):
    return (profile["high_seconds"] <= MAX_HIGH_SECONDS and
            profile["high_run_seconds"] <= MAX_HIGH_RUN_SECONDS and
            profile["high_excess"] <= MAX_HIGH_EXCESS_FTP_SECONDS and
            profile["cv"] <= MAX_MIXED_CV)


def _profile_differences(a, b):
    return {"high_seconds": abs(a["high_seconds"]-b["high_seconds"]),
            "high_run_seconds": abs(a["high_run_seconds"]-b["high_run_seconds"]),
            "high_excess": abs(a["high_excess"]-b["high_excess"]),
            "recent_power": abs(a["recent_power"]-b["recent_power"]),
            "recent60_power": abs(a["recent60_power"]-b["recent60_power"]),
            "cv": abs(a["cv"]-b["cv"]),
            "share": max(abs(x-y) for x,y in zip(a["shares"],b["shares"]))}


_PROFILE_LIMITS = {"high_seconds": MAX_HIGH_SECONDS_DIFF,
    "high_run_seconds": MAX_HIGH_SECONDS_DIFF, "high_excess": MAX_EXCESS_DIFF,
    "recent_power": MAX_RECENT_POWER_DIFF, "recent60_power": MAX_RECENT_POWER_DIFF,
    "cv": MAX_CV_DIFFERENCE_PP, "share": MAX_PROFILE_SHARE_DIFF}


def _mixed_profiles_match(a, b):
    return all(v <= _PROFILE_LIMITS[k] for k,v in _profile_differences(a,b).items())


def _maximum_matching(edges):
    """Maximum cardinality via augmenting paths; deterministic, not min-cost.

    Edges already passed all physiological gates. No HR-based ranking.
    """
    adjacency = {}
    for _, i, j in sorted(edges):
        adjacency.setdefault(i, []).append(j)
    left, right = {}, {}
    for root in sorted(adjacency):
        queue = deque([root]); seen_left = {root}; parent = {}; free = None
        while queue and free is None:
            i = queue.popleft()
            for j in adjacency[i]:
                if j in parent:
                    continue
                parent[j] = i
                if j not in right:
                    free = j
                    break
                other = right[j]
                if other not in seen_left:
                    seen_left.add(other); queue.append(other)
        while free is not None:
            i = parent[free]
            old = left.get(i)
            left[i] = free; right[free] = i
            free = old
    return sorted(left.items())


def _distribution(values):
    if not values:
        return None
    ordered = sorted(values)
    return {"count": len(ordered), "min": round(ordered[0], 4),
            "median": round((ordered[(len(ordered)-1)//2]+ordered[len(ordered)//2])/2, 4),
            "p90": round(ordered[(9*(len(ordered)-1))//10], 4), "max": round(ordered[-1], 4)}


def _numeric(value, *, positive=False):
    if type(value) not in (int, float):
        return None
    try:
        if not isfinite(value) or value < 0 or (positive and value == 0):
            return None
    except (OverflowError, TypeError):
        return None
    return value


def _finite(value):
    try:
        return type(value) in (int, float) and isfinite(value)
    except (TypeError, OverflowError):
        return False


def _rounded(value, digits=2):
    return round(value, digits) if value is not None else None


def _sample(record, key):
    if not isinstance(record, Mapping):
        return None
    value = _numeric(record.get(key), positive=key == "heart_rate")
    # Broad sensor corruption guards, not athlete-specific physiological limits.
    maximum = {"power": 10000, "heart_rate": 350, "cadence": 400}[key]
    return value if value is not None and value <= maximum and (key != "heart_rate" or value >= 20) else None


def _coverage_mean(values, expected, coverage=MIN_HR_COVERAGE):
    return mean(values) if expected and len(values) / expected >= coverage else None


def _window(data, start, duration):
    """Only complete one-second windows; no interpolation across FIT gaps."""
    if start < 0:
        return None
    values = [data.get(i) for i in range(start, start + duration)]
    return values if all(value is not None for value in values) else None


def _runs(power, predicate):
    """Observed consecutive runs, with no merging across missing seconds."""
    start = end = None
    for t, value in sorted(power.items()):
        if not predicate(value):
            if start is not None:
                yield start, end
                start = end = None
            continue
        if start is None or t != end + 1:
            if start is not None:
                yield start, end
            start = t
        end = t
    if start is not None:
        yield start, end


def _normalized_power(power, span):
    """30-second trailing mean, fourth-power mean; requires complete data.

    This is an explicitly computed estimate, not the device's reported NP.
    A complete 5-minute minimum is required, and the first 29 seconds do not
    contribute rolling means. Zero power is retained.
    """
    if span < 300 or len(power) != span or max(power, default=-1) != span - 1:
        return None
    values = [power[i] for i in range(span)]
    running = sum(values[:30])
    # Scale before taking fourth powers to avoid overflow on malformed inputs.
    scale = max(values)
    if scale == 0:
        return 0.0
    fourth_sum = (running / 30 / scale) ** 4
    for i in range(30, span):
        running += values[i] - values[i - 30]
        fourth_sum += (max(0.0, running) / 30 / scale) ** 4
    return scale * (fourth_sum / (span - 29)) ** 0.25


def _observed_np(power, span):
    """Separate diagnostic: rolling means only within contiguous observed runs.

    No filling gaps. At least 300 rolling endpoints and 95% of possible
    endpoints required; never replaces complete-record NP or NP/AP.
    """
    possible = max(0, span-29)
    count = 0; fourth = 0.0
    for a,b in _runs(power, lambda _: True):
        if b-a+1 < 30:
            continue
        running = sum(power[t] for t in range(a,a+30))
        fourth += (running/30)**4; count += 1
        for t in range(a+30,b+1):
            running += power[t]-power[t-30]
            fourth += (max(0,running)/30)**4; count += 1
    coverage = count/possible if possible else 0.0
    return {"observed_np_estimate_watts": _rounded((fourth/count)**.25) if count >= 300 and coverage >= .95 else None,
            "rolling_endpoints_count": count, "possible_rolling_endpoints_count": possible,
            "rolling_endpoint_coverage_ratio": _rounded(coverage,6)}


def _burst_summary(power, hr, ftp, ignore_hr):
    threshold = HIGH_POWER * ftp
    runs = list(_runs(power, lambda v: v >= threshold))
    counts = Counter()
    examples = []
    previous_short_end = None
    for start, end in runs:
        duration = end - start + 1
        bounded = (start - 1 in power and end + 1 in power
                   and power[start - 1] < threshold and power[end + 1] < threshold)
        if not bounded:
            counts["unbounded_effort_runs_count"] += 1
            continue
        if duration < MIN_BURST_SECONDS:
            counts["isolated_high_power_runs_count"] += 1
            continue
        if duration > MAX_BURST_SECONDS:
            counts["sustained_efforts_count"] += 1
            continue
        counts["short_bursts_count"] += 1
        previous = _window(power, start - PREVIOUS_SECONDS, PREVIOUS_SECONDS)
        values = [power[t] for t in range(start, end + 1)]
        def hr_mean(a, length):
            if ignore_hr or _window(power, a, length) is None:
                return None
            return _coverage_mean([hr[t] for t in range(a, a + length) if t in hr], length)
        example = {"start_offset_seconds": start, "duration_seconds": duration,
                   "average_power_watts": _rounded(mean(values)), "peak_power_watts": max(values),
                   "previous_power_watts": _rounded(mean(previous)) if previous is not None else None,
                   "since_previous_short_seconds": start - previous_short_end - 1 if previous_short_end is not None else None,
                   "heart_rate_before_bpm": _rounded(hr_mean(start - 30, 30)),
                   "heart_rate_during_bpm": _rounded(hr_mean(start, duration)),
                   "checkpoints": []}
        for checkpoint in (30, 60, 120):
            follow = _window(power, end + 1, checkpoint)
            # Describe observed HR/power only when there was no new high-power effort.
            eligible = follow is not None and max(follow) < threshold
            a = end + checkpoint - 9
            example["checkpoints"].append({"seconds_after": checkpoint,
                "power_watts": _rounded(mean(follow[-10:])) if eligible else None,
                "heart_rate_bpm": _rounded(hr_mean(a, 10)) if eligible else None})
        examples.append(example)
        previous_short_end = end
    # Prefer informative post-effort observations; chronological display.
    examples = sorted(sorted(examples, key=lambda e: (-sum(c["heart_rate_bpm"] is not None for c in e["checkpoints"]),
        -sum(c["power_watts"] is not None for c in e["checkpoints"]), e["start_offset_seconds"]))[:MAX_BURST_EXAMPLES],
        key=lambda e: e["start_offset_seconds"])
    return {"high_intensity_runs_count": len(runs),
            **{name: counts[name] for name in ("short_bursts_count", "sustained_efforts_count",
                "isolated_high_power_runs_count", "unbounded_effort_runs_count")},
            "omitted_short_examples_count": counts["short_bursts_count"] - len(examples),
            "examples": examples}


def _empty_result(raw_count=None):
    return {"status": "insufficient_data", "method": METHOD,
            "diagnostics": {"raw_records_count": raw_count}, "summary": {}, "bursts": {},
            "windows_summary": {}, "windows": [], "limitations": [], "fitness_change": None}


def analyze_indexed_variable_aerobic(indexed, ftp, *, ignore_power=False,
                                     ignore_heart_rate=False, raw_records_count=None, window_mode=STRICT_MODE):
    """Analyze prepared {datetime: FIT record} without mutating input.

    One record represents one observed second, not full elapsed activity time.
    'windows' is an internal diagnostic, never sent to Gemma.
    """
    if type(ignore_power) is not bool or type(ignore_heart_rate) is not bool:
        raise ValueError("ignore flags must be bool")
    if window_mode not in (STRICT_MODE, MIXED_MODE):
        raise ValueError("unknown window mode")
    result = _empty_result(raw_records_count)
    if not isinstance(indexed, Mapping):
        raise TypeError("indexed must be a mapping")
    if ignore_power:
        result.update(status="power_ignored", limitations=["power_ignored"])
        return result
    if _numeric(ftp, positive=True) is None or not 1 <= ftp <= 2000:
        result["limitations"].append("invalid_or_missing_ftp")
        return result
    if not indexed:
        result["limitations"].append("missing_fit_records")
        return result
    if not all(isinstance(t, datetime) for t in indexed):
        result["limitations"].append("invalid_fit_timestamps")
        return result
    try:
        ordered = sorted(indexed)
        first = ordered[0]
        aligned = {}
        for t in ordered:
            offset = (t - first).total_seconds()
            if offset >= 0 and offset.is_integer():
                aligned[int(offset)] = indexed[t]
    except (TypeError, ValueError, OverflowError):
        result["limitations"].append("invalid_fit_timestamps")
        return result
    span = max(aligned, default=-1) + 1
    power, hr, cadence = {}, {}, {}
    for t, record in aligned.items():
        p = _sample(record, "power")
        if p is not None:
            power[t] = p
        h = None if ignore_heart_rate else _sample(record, "heart_rate")
        if h is not None:
            hr[t] = h
        c = _sample(record, "cadence")
        if c is not None:
            cadence[t] = c
    dropped = (raw_records_count - len(indexed) if type(raw_records_count) is int
               and raw_records_count >= len(indexed) else None)
    result["diagnostics"].update(indexed_records_count=len(indexed), aligned_seconds_count=len(aligned),
        dropped_records_count=dropped, unaligned_records_count=len(indexed) - len(aligned),
        observed_span_seconds=span, missing_timestamp_seconds=span - len(aligned),
        power_seconds=len(power), missing_power_seconds=span-len(power),
        heart_rate_seconds=None if ignore_heart_rate else len(hr), cadence_seconds=len(cadence),
        power_coverage_ratio=_rounded(len(power)/span, 6),
        heart_rate_coverage_ratio=None if ignore_heart_rate else _rounded(len(hr)/span, 6),
        cadence_coverage_ratio=_rounded(len(cadence)/span, 6))
    limitations = result["limitations"]
    if dropped:
        limitations.append("fit_records_removed_by_preparation")
    if len(indexed) != len(aligned):
        limitations.append("unaligned_fit_timestamps")
    if len(power) != span:
        limitations.append("incomplete_power_recording")
    if ignore_heart_rate:
        limitations.append("heart_rate_ignored")
    elif len(hr)/span < MIN_HR_COVERAGE:
        limitations.append("incomplete_heart_rate_recording")
    if not power:
        limitations.append("missing_power_records")
        return result
    low, high = AEROBIC_LOW * ftp, AEROBIC_HIGH * ftp
    all_power = list(power.values())
    average = mean(all_power)
    np = _normalized_power(power, span)
    result["diagnostics"]["observed_np"] = _observed_np(power, span)
    if np is None:
        limitations.append("normalized_power_unavailable")
    result["summary"] = {"average_power_watts": _rounded(average),
        "normalized_power_watts": _rounded(np),
        "np_ap_percent": _rounded(100*np/average) if np is not None and average > 0 else None,
        "mechanical_work_kj": _rounded(sum(all_power)/1000),
        "power_cv_percent": _rounded(100*pstdev(all_power)/average) if average > 0 else None,
        "coasting_seconds": sum(p == 0 for p in all_power),
        "coasting_ratio": _rounded(sum(p == 0 for p in all_power)/len(all_power), 6),
        "below_aerobic_seconds": sum(p < low for p in all_power),
        "aerobic_range_seconds": sum(low <= p <= high for p in all_power),
        "above_aerobic_seconds": sum(p > high for p in all_power),
        "above_aerobic_runs_count": sum(1 for _ in _runs(power, lambda p:p > high)),
        "short_above_aerobic_runs_count": sum(1 for a,b in _runs(power, lambda p:p > high)
            if MIN_BURST_SECONDS <= b-a+1 <= MAX_BURST_SECONDS and a-1 in power and b+1 in power
            and power[a-1] <= high and power[b+1] <= high),
        "high_intensity_seconds": sum(p >= HIGH_POWER*ftp for p in all_power)}
    result["bursts"] = _burst_summary(power, hr, ftp, ignore_heart_rate)
    # Accumulated work is known only if every preceding second has valid power.
    running_work = 0.0
    contiguous_before = 0
    preceding_work = {0: 0.0}
    for t, p in sorted(power.items()):
        if t != contiguous_before:
            break
        running_work += p
        contiguous_before += 1
        if contiguous_before % (SLIDE_SECONDS if window_mode == MIXED_MODE else WINDOW_SECONDS) == 0:
            preceding_work[contiguous_before] = running_work / 1000
    # Observed prefix work is a lower bound, never imputed or called complete.
    prefix = {}
    observed_work = 0.0
    observed_count = 0
    longest_gap = 0
    previous_t = -1
    step_prefix = SLIDE_SECONDS if window_mode == MIXED_MODE else WINDOW_SECONDS
    for t, watts in sorted(power.items()):
        longest_gap = max(longest_gap, t - previous_t - 1)
        if t % step_prefix == 0 and t > 0:
            prefix[t] = (observed_work / 1000, observed_count / t, longest_gap)
        observed_work += watts
        observed_count += 1
        previous_t = t
    power_windows = 0
    paired_total = 0
    rejected = Counter()
    # Do not iterate over unobserved, potentially corrupt multi-day timestamp spans.
    step = SLIDE_SECONDS if window_mode == MIXED_MODE else WINDOW_SECONDS
    starts = sorted({t//step*step for t in power})
    next_start = 0
    for start in starts:
        if start < next_start:
            continue
        values = _window(power, start, WINDOW_SECONDS)
        if values is None:
            rejected["incomplete_power"] += 1
            continue
        avg = mean(values)
        if not low <= avg <= high:
            rejected["average_outside_band"] += 1
            continue
        wide_share = sum(WIDE_LOW*ftp <= p <= WIDE_HIGH*ftp for p in values)/WINDOW_SECONDS
        if wide_share < (0.50 if window_mode == MIXED_MODE else MIN_BAND_SHARE):
            rejected["variable_outside_wide_band"] += 1
            continue
        if window_mode == STRICT_MODE and max(values) >= HIGH_POWER*ftp:
            rejected["high_power_inside_window"] += 1
            continue
        previous = _window(power, start-PREVIOUS_SECONDS, PREVIOUS_SECONDS)
        if previous is None:
            rejected["missing_previous_power"] += 1
            continue
        if window_mode == STRICT_MODE and max(previous) >= HIGH_POWER*ftp:
            rejected["recent_high_power"] += 1
            continue
        profile = prior_profile = None
        if window_mode == MIXED_MODE:
            profile, prior_profile = _mixed_profile(values, ftp), _mixed_profile(previous, ftp)
            if not _mixed_allowed(profile) or not _mixed_allowed(prior_profile):
                rejected["mixed_excessive_intensity"] += 1
                continue
        power_windows += 1
        next_start = start + WINDOW_SECONDS
        paired = [t for t in range(start, start+WINDOW_SECONDS) if t in hr]
        paired_total += len(paired)
        if ignore_heart_rate or len(paired)/WINDOW_SECONDS < MIN_HR_COVERAGE:
            rejected["missing_paired_heart_rate"] += 1
            continue
        paired_p = mean(power[t] for t in paired)
        paired_hr = mean(hr[t] for t in paired)
        if not low <= paired_p <= high:
            rejected["paired_power_outside_band"] += 1
            continue
        result["windows"].append({"start_offset_seconds": start, "duration_seconds": WINDOW_SECONDS,
            "paired_seconds": len(paired), "average_paired_power_watts": paired_p,
            "average_heart_rate_bpm": paired_hr,
            "average_cadence_rpm": _coverage_mean([cadence[t] for t in paired if t in cadence], len(paired)),
            "previous_power_watts": mean(previous), "wide_band_share": wide_share,
            "power_cv_percent": 100*pstdev(values)/avg if avg else 0,
            "accumulated_work_kj": preceding_work.get(start),
            "observed_prefix_work_kj": prefix[start][0],
            "prefix_power_coverage": prefix[start][1],
            "prefix_max_gap_seconds": prefix[start][2],
            **({"window_mode": MIXED_MODE, "profile": profile, "previous_profile": prior_profile}
               if window_mode == MIXED_MODE else {})})
    windows = result["windows"]
    count = sum(w["paired_seconds"] for w in windows)
    def weighted(key):
        return _rounded(sum(w[key]*w["paired_seconds"] for w in windows)/count) if count else None
    result["windows_summary"] = {"status": "partial" if windows else "insufficient_data", "window_seconds": WINDOW_SECONDS, "previous_seconds": PREVIOUS_SECONDS,
        "eligible_power_windows_count": power_windows, "physiology_windows_count": len(windows),
        "eligible_power_seconds": power_windows*WINDOW_SECONDS,
        "paired_seconds": None if ignore_heart_rate else count,
        "eligible_pair_coverage_ratio": None if ignore_heart_rate or not power_windows else _rounded(paired_total/(power_windows*WINDOW_SECONDS), 6),
        "average_paired_power_watts": weighted("average_paired_power_watts"),
        "average_heart_rate_bpm": weighted("average_heart_rate_bpm"),
        "paired_power_to_hr_ratio": _rounded(sum(w["average_paired_power_watts"]*w["paired_seconds"] for w in windows)
            / sum(w["average_heart_rate_bpm"]*w["paired_seconds"] for w in windows), 6) if count else None,
        "rejected_window_counts": dict(sorted(rejected.items()))}
    if window_mode == MIXED_MODE:
        result["windows_summary"]["window_mode"] = MIXED_MODE
        limitations.append("mixed_sliding_profile_limited")
    if not windows:
        limitations.append("no_eligible_variable_hr_windows")
    # Never present this as stable drift, a fitness test or a training mode detector.
    limitations.append("variable_window_method_not_classical_drift")
    result["status"] = "partial"
    return result


def analyze_variable_aerobic_workout(records, ftp, *, ignore_power=False, ignore_heart_rate=False, window_mode=STRICT_MODE):
    """Adapter to the existing FIT preparation contract (timestamp-indexed records)."""
    from src.analytics.workout_effort_comparison import prepare_effort_records
    if records is None:
        records = []
    if isinstance(records, (Mapping, str, bytes)):
        raise TypeError("records must be FIT records, not a mapping or text")
    if not isinstance(records, (list, tuple)):
        records = list(records)
    indexed = prepare_effort_records(records) if not ignore_power else {}
    return analyze_indexed_variable_aerobic(indexed, ftp, ignore_power=ignore_power,
        ignore_heart_rate=ignore_heart_rate, raw_records_count=len(records), window_mode=window_mode)


def _comparison_result(status="insufficient_data", *, limitations=(), blockers=()):
    return {"status": status, "matched_pairs_count": 0, "minimum_pairs_count": MIN_COMPARE_PAIRS,
            "cadence_comparable_pairs_count": 0, "mean_power_difference_watts": None,
            "mean_absolute_power_difference_watts": None, "mean_window_efficiency_change_percent": None,
            "mean_heart_rate_difference_bpm": None, "mean_previous_power_difference_watts": None,
            "mean_accumulated_work_difference_kj": None, "mean_cadence_difference_rpm": None,
            "limitations": list(limitations), "blockers": list(blockers)}


def compare_variable_windows(reference, candidate, *, historical=False, limitations=(), blockers=(), policy=None):
    """One-to-one matching based on power/load/cadence, never on HR differences.

    reference minus candidate. For within-workout, reference is later, candidate
    earlier. For history, require near elapsed time and comparable known work.
    The mean is over matched window pairs, not all seconds or the whole ride.
    """
    output = _comparison_result(limitations=limitations, blockers=blockers)
    if blockers:
        output["status"] = "not_comparable"
        return output
    if policy not in (None, BAND_POLICY):
        raise ValueError("unknown comparison policy")
    band = policy == BAND_POLICY
    edges = []
    observed_edges = set()
    rejected, sole, first_failure = Counter(), Counter(), Counter()
    differences = {}
    nearest = None
    def record(key, value, limit, reasons):
        differences.setdefault(key, []).append(value)
        if value > limit:
            reasons.append(key)
    mixed = any(w.get("window_mode") == MIXED_MODE for w in reference)
    for i, a in enumerate(reference):
        for j, b in enumerate(candidate):
            reasons = []
            mode = a.get("window_mode", STRICT_MODE)
            if mode != b.get("window_mode", STRICT_MODE):
                reasons.append("different_window_mode")
            elif band and mode != MIXED_MODE:
                reasons.append("band_requires_mixed_windows")
            elif mode == MIXED_MODE:
                for field in ("profile", "previous_profile"):
                    for key, value in _profile_differences(a[field], b[field]).items():
                        if band:
                            # Coarse load distribution and recent 60 s load, not
                            # redundant CV/share/30 s gates. High-power dose remains gated.
                            limits = {"share": .25, "recent60_power": 20.0,
                                      "high_seconds": 6, "high_run_seconds": 6, "high_excess": 3.0}
                            if key in limits:
                                record(field+"."+key, value, limits[key], reasons)
                        else:
                            record(field+"."+key, value, _PROFILE_LIMITS[key], reasons)
            dp = abs(a["average_paired_power_watts"] - b["average_paired_power_watts"])
            prior = abs(a["previous_power_watts"] - b["previous_power_watts"])
            cv = abs(a["power_cv_percent"] - b["power_cv_percent"])
            share = abs(a["wide_band_share"] - b["wide_band_share"])
            for key, value, limit in (("power_watts",dp,MAX_POWER_DIFFERENCE_WATTS),
                    ("previous_power_watts",prior,MAX_PREVIOUS_POWER_DIFFERENCE_WATTS),
                    ("power_cv_pp",cv,MAX_CV_DIFFERENCE_PP),
                    ("wide_band_share",share,MAX_BAND_SHARE_DIFFERENCE+1e-12)):
                if not band or key in ("power_watts", "previous_power_watts", "power_cv_pp"):
                    record(key,value,limit,reasons)
            ca, cb = a["average_cadence_rpm"], b["average_cadence_rpm"]
            both_cadence = ca is not None and cb is not None
            if both_cadence:
                record("cadence_rpm",abs(ca-cb),MAX_CADENCE_DIFFERENCE_RPM,reasons)
            elapsed = abs(a["start_offset_seconds"] - b["start_offset_seconds"])
            aw, bw = a["accumulated_work_kj"], b["accumulated_work_kj"]
            if historical:
                record("elapsed_seconds",elapsed,MAX_HISTORICAL_ELAPSED_DIFFERENCE_SECONDS,reasons)
                if aw is None or bw is None:
                    def observed(w):
                        if w.get("accumulated_work_kj") is not None:
                            return w["accumulated_work_kj"]
                        coverage = w.get("prefix_power_coverage", 0)
                        gap = w.get("prefix_max_gap_seconds")
                        work = w.get("observed_prefix_work_kj")
                        if (MIN_PREFIX_COVERAGE <= coverage < 1 and gap is not None
                                and gap <= MAX_PREFIX_GAP_SECONDS and _numeric(work) is not None and work >= 0):
                            return work
                        return None
                    oa, ob = observed(a), observed(b)
                    if band and oa is not None and ob is not None:
                        record("observed_accumulated_work_ratio", abs(oa-ob)/max(oa,ob) if max(oa,ob) else 0,
                               MAX_HISTORICAL_WORK_DIFFERENCE_RATIO, reasons)
                        observed_edges.add((i,j))
                    else:
                        reasons.append("unknown_accumulated_work")
                else:
                    record("accumulated_work_ratio",abs(aw-bw)/max(aw,bw) if max(aw,bw) else 0,
                           MAX_HISTORICAL_WORK_DIFFERENCE_RATIO,reasons)
            if reasons:
                rejected.update(reasons); first_failure[reasons[0]] += 1
                if len(reasons)==1:
                    sole[reasons[0]] += 1
                rank=(len(reasons),dp,prior,i,j)
                if nearest is None or rank < nearest[0]:
                    nearest=(rank,{"reference_start":a["start_offset_seconds"],
                        "candidate_start":b["start_offset_seconds"],"reasons":reasons})
                continue
            edges.append(((not both_cadence, dp, prior, cv, elapsed, i, j), i, j))
    greedy, used_a, used_b = [], set(), set()
    for _, i, j in sorted(edges):
        if i in used_a or j in used_b:
            continue
        used_a.add(i); used_b.add(j); greedy.append((i,j))
    # Preserve accepted strict-mode output; improve mixed cardinality only.
    chosen = _maximum_matching(edges) if mixed else greedy
    pairs = [(reference[i],candidate[j]) for i,j in chosen]
    output["pair_diagnostics"] = {"potential_pairs_count":len(reference)*len(candidate),
        "eligible_edges_count":len(edges),"rejected_pairs_count":sum(first_failure.values()),
        "all_rejection_counts":dict(sorted(rejected.items())),
        "sole_rejection_counts":dict(sorted(sole.items())),
        "first_rejection_counts":dict(sorted(first_failure.items())),
        "difference_distributions":{k:_distribution(v) for k,v in sorted(differences.items())},
        "nearest_rejected_pair":nearest[1] if nearest else None,
        "greedy_pairs_count":len(greedy),"matching_algorithm":"maximum_cardinality" if mixed else "legacy_greedy",
        "selected_offsets":[[reference[i]["start_offset_seconds"],candidate[j]["start_offset_seconds"]] for i,j in chosen]}
    if band:
        output["comparison_policy"] = BAND_POLICY
        output["limitations"].append("band_load_limited")
        output["observed_prefix_pairs_count"] = sum(edge in observed_edges for edge in chosen)
        if output["observed_prefix_pairs_count"]:
            output["limitations"].append("observed_prefix_work_limited")
    output["matched_pairs_count"] = len(pairs)
    cadence_pairs = [(a,b) for a,b in pairs if a["average_cadence_rpm"] is not None and b["average_cadence_rpm"] is not None]
    output["cadence_comparable_pairs_count"] = len(cadence_pairs)
    if len(cadence_pairs) < len(pairs):
        output["limitations"].append("incomplete_cadence_comparison")
    if not historical:
        output["limitations"].append("within_workout_accumulated_load_differs")
    if any(w.get("window_mode") == MIXED_MODE for w in reference):
        output["limitations"].append("mixed_sliding_profile_limited")
    output["limitations"].extend(["variable_window_method_not_classical_drift", "heart_rate_lag_not_eliminated", "maximum_cardinality_matching" if mixed else "greedy_variable_matching"])
    if len(pairs) < MIN_COMPARE_PAIRS:
        output["limitations"].append("insufficient_variable_pairs")
        return output
    def delta(key, subset=pairs):
        if not subset or any(a[key] is None or b[key] is None for a,b in subset):
            return None
        return _rounded(mean(a[key]-b[key] for a,b in subset))
    output.update(status="partial", mean_power_difference_watts=delta("average_paired_power_watts"),
        mean_heart_rate_difference_bpm=delta("average_heart_rate_bpm"),
        mean_absolute_power_difference_watts=_rounded(mean(abs(a["average_paired_power_watts"]-b["average_paired_power_watts"]) for a,b in pairs)),
        mean_window_efficiency_change_percent=_rounded(mean(100*((a["average_paired_power_watts"]/a["average_heart_rate_bpm"])
            /(b["average_paired_power_watts"]/b["average_heart_rate_bpm"])-1) for a,b in pairs)),
        mean_previous_power_difference_watts=delta("previous_power_watts"),
        mean_accumulated_work_difference_kj=delta("accumulated_work_kj"),
        mean_cadence_difference_rpm=delta("average_cadence_rpm") if len(cadence_pairs) == len(pairs) else None)
    if output["mean_accumulated_work_difference_kj"] is None:
        output["limitations"].append("incomplete_accumulated_load")
    return output


def compare_with_band_fallback(reference, candidate, **kwargs):
    original = compare_variable_windows(reference, candidate, **kwargs)
    if (original["status"] == "insufficient_data" and reference and candidate
            and all(w.get("window_mode") == MIXED_MODE for w in [*reference, *candidate])):
        alternative = compare_variable_windows(reference, candidate, policy=BAND_POLICY, **kwargs)
        alternative["original_pair_diagnostics"] = original.get("pair_diagnostics", {})
        # Never combine pair sets across policies.
        return alternative
    return original


def compare_variable_workout_halves(analysis):
    """Chronological halves of observed span, excluding crossing windows."""
    span = analysis.get("diagnostics", {}).get("observed_span_seconds", 0)
    windows = analysis.get("windows", [])
    midpoint = span/2
    early = [w for w in windows if w["start_offset_seconds"]+w["duration_seconds"] <= midpoint]
    late = [w for w in windows if w["start_offset_seconds"] >= midpoint]
    result = compare_with_band_fallback(late, early)
    result.update(early_windows_count=len(early), late_windows_count=len(late))
    return result


def assess_variable_conditions(reference, candidate):
    """Conservative historical gate; unknown conditions remain visible."""
    reference, candidate = reference or {}, candidate or {}
    limits, blocks = [], []
    if reference.get("ignore_power") is True or candidate.get("ignore_power") is True:
        blocks.append("power_ignored")
    if reference.get("ignore_heart_rate") is True or candidate.get("ignore_heart_rate") is True:
        blocks.append("heart_rate_ignored")
    a,b = reference.get("environment"),candidate.get("environment")
    if a in ("indoor","outdoor") and b in ("indoor","outdoor"):
        if a != b:
            blocks.append("different_environment")
    else:
        limits.append("unknown_environment")
    a,b = reference.get("power_meter"),candidate.get("power_meter")
    def known_meter(v):
        return isinstance(v,str) and v.strip().lower() not in {"", "unknown", "none", "n/a"}
    if known_meter(a) and known_meter(b):
        if a != b:
            blocks.append("different_power_meter")
    else:
        limits.append("unknown_power_meter")
    a,b = reference.get("average_temperature"),candidate.get("average_temperature")
    if _finite(a) and _finite(b):
        if abs(a-b)>MAX_TEMPERATURE_DIFFERENCE_C:
            blocks.append("different_temperature")
    else:
        limits.append("unknown_temperature")
    return limits, blocks


def _utc_date(value):
    try:
        value = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        if not isinstance(value, datetime):
            return None
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def build_variable_aerobic_analysis(records, ftp, conditions, historical_workouts=(), *,
                                    reference_activity_id=None, reference_start_date=None, days=30):
    """Public unified result. Historical inputs come from existing 30-day FIT selection.

    No FIT download, no raw time series in output. Historical rows are limited to
    three physiologically usable analogues, with explicit counts of rejected rows.
    """
    if type(days) is not int or days <= 0:
        raise ValueError("days must be a positive integer")
    reference_date = _utc_date(reference_start_date)
    conditions = conditions or {}
    current = analyze_variable_aerobic_workout(records, ftp,
        ignore_power=conditions.get("ignore_power") is True,
        ignore_heart_rate=conditions.get("ignore_heart_rate") is True)
    # Preserve the accepted strict path. Only attempt the independent mixed
    # method when strict coverage cannot support even the minimum pair count.
    mode = STRICT_MODE
    strict_count = len(current["windows"])
    if (0 < strict_count < MIN_COMPARE_PAIRS or
            (strict_count == 0 and current.get("summary", {}).get("aerobic_range_seconds", 0) >= 6*WINDOW_SECONDS)):
        if conditions.get("ignore_heart_rate") is not True:
            mixed = analyze_variable_aerobic_workout(records, ftp,
                ignore_power=conditions.get("ignore_power") is True,
                ignore_heart_rate=False, window_mode=MIXED_MODE)
            if len(mixed["windows"]) > strict_count:
                current = mixed
                mode = MIXED_MODE
                current["windows_summary"]["strict_physiology_windows_count"] = strict_count
    result = {k:v for k,v in current.items() if k != "windows"}
    result["within_workout"] = compare_variable_workout_halves(current)
    selected = []
    history_count = compared = insufficient = blocked = 0
    skipped = Counter()
    pair_rejections = Counter(); pair_sole = Counter(); potential_pairs = eligible_edges = 0
    seen_ids = {reference_activity_id}
    for candidate in historical_workouts:
        history_count += 1
        if not isinstance(candidate, Mapping):
            skipped["invalid_or_duplicate_history_identity"] += 1
            continue
        aid, date = candidate.get("activity_id"), candidate.get("start_date")
        parsed = _utc_date(date)
        if not isinstance(aid,str) or not aid or aid in seen_ids or parsed is None:
            skipped["invalid_or_duplicate_history_identity"] += 1
            continue
        seen_ids.add(aid)
        if reference_date is None or not reference_date-timedelta(days=days) <= parsed < reference_date:
            skipped["outside_variable_history_period"] += 1
            continue
        if len(current["windows"]) < MIN_COMPARE_PAIRS:
            skipped["insufficient_current_variable_windows"] += 1
            continue
        history_ftp = candidate.get("ftp")
        if _numeric(history_ftp, positive=True) is None or not 1 <= history_ftp <= 2000:
            skipped["invalid_or_missing_ftp"] += 1
            continue
        if not candidate.get("records"):
            skipped["missing_fit_records"] += 1
            continue
        candidate_conditions = candidate.get("conditions") or {}
        limits, blocks = assess_variable_conditions(conditions, candidate_conditions)
        if blocks:
            blocked += 1
            for reason in blocks:
                skipped[reason] += 1
            continue
        historical = analyze_variable_aerobic_workout(candidate["records"], history_ftp,
            ignore_power=candidate_conditions.get("ignore_power") is True,
            ignore_heart_rate=candidate_conditions.get("ignore_heart_rate") is True, window_mode=mode)
        compared += 1
        comparison = compare_with_band_fallback(current["windows"], historical["windows"], historical=True,
            limitations=limits)
        pd = comparison.get("pair_diagnostics", {})
        pair_rejections.update(pd.get("all_rejection_counts", {}))
        pair_sole.update(pd.get("sole_rejection_counts", {}))
        potential_pairs += pd.get("potential_pairs_count", 0)
        eligible_edges += pd.get("eligible_edges_count", 0)
        if comparison["status"] != "partial":
            insufficient += 1
            skipped["insufficient_variable_pairs"] += 1
            continue
        selected.append({"activity_id":aid,"start_date":parsed.isoformat(),"candidate_ftp":history_ftp,
            "ftp_source":candidate.get("ftp_source"),
            "reference_windows_count":len(current["windows"]), "candidate_windows_count":len(historical["windows"]),
            **comparison})
    selected.sort(key=lambda c:(c.get("comparison_policy") == BAND_POLICY, -c["matched_pairs_count"], c["mean_absolute_power_difference_watts"], c["start_date"],c["activity_id"]))
    result["history_summary"] = {"period_days":days,"candidate_workouts_count":history_count,
        "compared_workouts_count":compared,"blocked_workouts_count":blocked,
        "insufficient_workouts_count":insufficient,"comparable_workouts_count":len(selected),
        "returned_workouts_count":min(len(selected),MAX_HISTORY_EXAMPLES),
        "omitted_workouts_count":max(0,len(selected)-MAX_HISTORY_EXAMPLES),
        "skipped_reason_counts":dict(sorted(skipped.items()))}
    result["history_pair_diagnostics"] = {"potential_pairs_count":potential_pairs, "eligible_edges_count":eligible_edges,
        "all_rejection_counts":dict(sorted(pair_rejections.items())), "sole_rejection_counts":dict(sorted(pair_sole.items()))}
    result["history"] = selected[:MAX_HISTORY_EXAMPLES]
    return result
