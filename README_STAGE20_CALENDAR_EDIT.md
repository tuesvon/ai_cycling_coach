# Stage 20 calendar edit candidate

Apply on top of Goals & Async. Only existing future, journal-owned events may be edited or deleted. Editing is limited to shortening the existing light/recovery workout, preserving power targets. No automatic replanning or retry. A deleted day remains reserved in the original journal; no automatic recreation. An uncertain operation requires manual reconciliation. External changes between final read and write cannot be atomically excluded by this implementation. Exact field equality intentionally rejects normalized or externally edited events. No production API writes were performed during development.

## Checks

- `python -m tests.test_stage20_calendar_edit`
- `python -m tests.test_stage20_calendar_journal`
- `python -m tests.test_stage20_calendar_routes`
- `python -m tests.test_stage20_concurrency`
- `python -m tests.test_stage20_workout_templates`
- `python -m tests.test_stage20_candidate`
- `python -m tests.test_real_stage20_calendar_edit` (read-only; no owned events means skipped; blocked events require inspection)
- `python -m tests.test_real_stage20_candidate`
- `python -m tests.test_real_stage20_workout_templates`

Manual acceptance: use a disposable, future workout created by the bot; cancel edit and verify no changes, confirm shortening and verify calendar, cancel deletion then confirm deletion and verify calendar. Never use a manually created or completed event for a destructive test. Check a manually created event is rejected at preview. Keep all tests. Stage 20 remains open: broader weekly adaptation and source settings, live integration acceptance, and documentation reconciliation remain outstanding.
