"""H4: immutable factual report + validated selection; one repair, safe fallback."""
from copy import deepcopy
from time import perf_counter

from src.assistant.workout_report_renderer import render_workout_report_sections, render_compact_workout_sections, bound_compact_report
from src.assistant.workout_report_llm_contract import (
    build_coaching_options, build_coaching_prompt, validate_coaching_response, prioritize_coaching_choices,
)


def assemble_workout_report(registry, response=None):
    """Rebuild factual sections independently; only validated Python-authored choices appear."""
    sections = render_workout_report_sections(registry)
    text = "\n\n".join(s["text"] for s in sections)
    validation = None
    if not registry["report_available"]:
        compact = bound_compact_report(registry, sections)
        return {"coach_report": text, "report_sections": sections, "report_validation": None,
                "compact_report": "\n\n".join(s["text"] for s in compact), "compact_report_sections": compact, "report_source": "deterministic_unavailable", "report_validation_status": "not_validated"}
    if response is not None:
        validation = validate_coaching_response(response, registry)
    valid = bool(validation and validation["status"] == "validated")
    options = build_coaching_options(registry)
    selected = validation["selected"] if valid else []
    choices = prioritize_coaching_choices(options, selected)
    model_ids = {o["option_id"] for o in selected}
    for kind, title in (("observation", "Интерпретация"), ("recommendation", "Рекомендации")):
        group = [o for o in choices if o["kind"] == kind]
        if group:
            sections.append({"section_id": "coach_" + kind,
                "text": "## " + title + "\n" + "\n".join("- " + o["text"] +
                    (" (выбор модели)" if o["option_id"] in model_ids else " (автоматический вывод Python)") for o in group),
                "fact_ids": list(dict.fromkeys(p for o in group for p in o["evidence_ids"]))})
    if not valid:
        sections.append({"section_id": "coach_unavailable",
            "text": "## Источник интерпретации\nОтвет модели не подтверждён. Факты и автоматические выводы сформированы Python.", "fact_ids": []})
    compact = render_compact_workout_sections(registry) + [s for s in sections if s["section_id"].startswith("coach_")]
    compact = bound_compact_report(registry, compact)
    return {"coach_report": "\n\n".join(s["text"] for s in sections), "report_sections": sections,
            "compact_report": "\n\n".join(s["text"] for s in compact), "compact_report_sections": compact,
            "displayed_coaching_options": choices, "report_validation": validation,
            "report_source": "hybrid" if valid else "deterministic_fallback",
            "report_validation_status": "validated" if valid else "validation_failed" if validation else "not_validated"}


def generate_hybrid_workout_report(registry, ask_model, question=None):
    """H4 orchestration. No analytics reload, no implicit legacy or cloud fallback."""
    snapshot = deepcopy(registry)
    started = perf_counter()
    result = assemble_workout_report(snapshot)
    timings = {}
    result.update(initial_report_validation=None, report_repair_attempts=0,
                  report_repair_status="not_needed", report_fallback_reason=None,
                  report_requires_review=True, report_validation_error_type=None,
                  coaching_scope="bounded_selection", question_answered=None,
                  report_timings_seconds=timings, fitness_change=None)
    def finish():
        timings["total"] = perf_counter() - started
        return result
    if not snapshot["report_available"]:
        return finish()
    if not build_coaching_options(snapshot):
        result["report_fallback_reason"] = "no_grounded_options"
        return finish()
    result["response_diagnostics"] = []
    repair_errors = None
    for attempt in range(2):
        if attempt:
            result.update(report_repair_attempts=1, report_repair_status="failed")
        phase = "repair" if attempt else "initial"
        try:
            prompt = build_coaching_prompt(snapshot, question, repair_errors)
        except (ValueError, TypeError, OverflowError) as error:
            result["report_fallback_reason"] = phase + "_prompt_failed"
            result["report_validation_error_type"] = type(error).__name__
            return finish()
        timings[phase + "_prompt_characters"] = len(prompt)
        start = perf_counter()
        try:
            answer = ask_model(prompt)
        except Exception as error:
            result["report_fallback_reason"] = phase + "_request_failed"
            result["report_validation_error_type"] = type(error).__name__
            return finish()
        finally:
            timings[phase + "_generation"] = perf_counter() - start
        start = perf_counter()
        # Empty/nonstring answers still go through full validation, not accepted as None.
        assembled = assemble_workout_report(snapshot, answer if isinstance(answer, str) else "")
        timings[phase + "_validation"] = perf_counter() - start
        result.update(assembled)
        validation = assembled["report_validation"]
        raw = answer.strip() if isinstance(answer, str) else ""
        # Shape only: no prompt, credentials, or raw model output in diagnostics.
        result["response_diagnostics"].append({"phase": phase, "characters": len(raw),
            "starts_object": raw.startswith("{"), "ends_object": raw.endswith("}"),
            "markdown_fence": raw.startswith("```"), "errors": list(validation["errors"])})
        if not attempt:
            result["initial_report_validation"] = validation
        if assembled["report_source"] == "hybrid":
            result.update(report_source="hybrid_repaired" if attempt else "hybrid",
                          report_repair_status="succeeded" if attempt else "not_needed",
                          report_fallback_reason=None)
            return finish()
        repair_errors = validation["errors"]
    result["report_fallback_reason"] = "repair_validation_failed"
    return finish()
