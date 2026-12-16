# Stage 20 — weekly settings candidate

Adds authorized device settings and conservative local adaptation of an existing active weekly plan. Preview and explicit confirmation are required. No remote calendar writes. Adaptation is deterministic: today rest decision and time caps only, never increases workload or moves workouts. No local plan creation in this patch; no automatic reconciliation with completed external activities. Only local status is used, so manually verify completion before confirming. Settings do not alter provider credentials or data-source routing. Existing onboarding remains accessible. Full Telegram integration not executed here. Stage 20 remains open.

Run from project root:

```powershell
python -m tests.test_stage20_weekly_settings
python -m tests.test_real_stage20_weekly_settings
python -m tests.test_stage20_candidate
python -m tests.test_stage20_calendar_edit
python -m tests.test_stage20_calendar_journal
python -m tests.test_stage20_calendar_routes
python -m tests.test_stage20_concurrency
python -m tests.test_stage20_workout_templates
```

Keep all tests. Stop bot and back up SQLite before installation. Roll back by restoring replaced files; do not delete revision history.
