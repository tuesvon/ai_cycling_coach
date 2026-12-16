# Stage 20 — calendar creation and weekly availability candidate
Apply on top of the accepted template patch. Backup source and SQLite, stop bot, extract into project root. No secrets or DB included. Do not commit until local acceptance.

New: weekly availability editing with confirmation; preview and confirmed creation of an easy/recovery workout on tomorrow's date; durable SQLite reservation, no automatic retry after uncertain results. Existing events block creation. The journal conservatively blocks another attempt for the same athlete and date even after failure or manual deletion. No automated reconciliation. A concurrent external calendar edit between read and POST cannot be excluded. No update/delete endpoints are enabled. Do not treat Stage 20 as complete.

API reference: https://forum.intervals.icu/t/api-access-to-intervals-icu/609 and https://forum.intervals.icu/t/uploading-planned-workouts-to-intervals-icu/63624

Checks from root:

```powershell
python -m tests.test_stage20_calendar_journal
python -m tests.test_stage20_calendar_routes
python -m tests.test_stage20_workout_templates
python -m tests.test_stage20_candidate
python -m tests.test_real_stage20_workout_templates
python -m tests.test_real_stage20_candidate
.\tests\run_stage19_tests.ps1 -Suite Synthetic
python -m pip check
```

Journal tests passed 8/8 in build environment; syntax checked. Telegram tests not executed there (aiogram absent). Real diagnostics are read-only; no live calendar write verified. For manual acceptance use a test athlete, choose training plan -> weekly availability, test cancellation and confirmation. Request an easy workout, enter minutes, preview tomorrow and cancel. Confirm only on an intentionally empty test date and check the remote workout structure. Do not try repeated writes after ambiguous result. Do not manually clear the journal without reconciliation. Keep tests. Remaining: advanced preferences, multi-goal selection, adaptive weekly planning, concurrent polling, update/delete and full acceptance. No new forecast until a stage is accepted.
