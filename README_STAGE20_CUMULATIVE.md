# Stage 20 cumulative acceptance candidate (not a closed stage)

Includes all five sequential patches since Candidate 1 Fix1. Last write wins for overlapping files. New: version notification, stale preference confirmation guard, two mocked route tests, unified test runner. No dependencies added. No secrets or DB included. Keep all existing tests. Stop bot and back up project and SQLite before extracting into project root.

## Commands

```powershell
.\tests\run_stage20_tests.ps1 -Suite Synthetic
.\tests\run_stage20_tests.ps1 -Suite Real
python -m src.telegram_bot
```

Real modules are diagnostics; SKIPPED is not a pass. Review each output. Do not send API keys or personal data in logs.

## Manual acceptance

1. /start: version notice, Continue, main menu, restart persistence. Guest must not access any feature.
2. Settings: source instructions, diagnostics, repeat, finish; devices preview/cancel/save; weekly availability preview/cancel/save; restart and verify settings.
3. Last workout: compact/full, no second model call; compare report facts and fallback label. Recovery and form: missing data must not be interpreted as good recovery.
4. Today: rest does not ask time; training asks minutes, validates range, exact sum of segments; unsupported intensity has no fabricated template. Verify next two days.
5. Goals: use dedicated test profile; cancel and confirm; choose among future goals. Ask coach; verify no secrets or other athlete data.
6. Calendar: use dedicated test athlete, empty future date; preview and cancel, then explicit confirm, verify actual structured workout in Intervals.icu. Repeat confirmation must not duplicate. Edit only own future workout, shorten, verify; delete only own test workout and verify. Never mutate manually created event, race, vacation or completed workout. If uncertain, inspect remotely, do not retry.
7. Weekly adaptation: existing local plan required; verify external completed activities manually before applying. Preview/cancel; apply once; check revisions, no calendar writes.
8. Two authorized test users plus guest: verify isolation, parallel responses and same-user serialization. Network failure and model failure must not leak secrets or report success.

## Still open

This package consolidates code, not a complete implementation of every remaining requirement. Provider routing/settings beyond existing onboarding and devices are not implemented. Target HR zones are not generated. No Telegram creation of local weekly plan or automatic reconciliation of local adaptations with external activities/calendar. Calendar creation restricted to easy/recovery, edits to shortening; deleted/uncertain days remain reserved, no reconciliation UI; external edits can race with API mutation. Long-term plan is a proposal, not persisted by Telegram. Full manual acceptance and real mutations not verified here. Stage 20 remains open. Do not commit as a completed stage.
