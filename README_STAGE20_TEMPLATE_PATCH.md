# Stage 20 — partial Candidate 2 (20.6)

Full replacement of coach_features.py and new workout_templates.py; two new tests. No dependencies, database changes or calendar writes. Existing tests remain untouched. Fixed templates for explicit Tempo, Threshold and VO2max; unknown focus, insufficient time or missing power zones fail closed. These templates are proposals, not validated individualized prescriptions. Heart-rate targets and calendar writes remain unfinished; all other unfinished Stage 20 work remains open. No stage is accepted by this package.

Stop bot, back up current files, extract into project root with replacement. Run:

```powershell
python -m tests.test_stage20_workout_templates
python -m tests.test_stage20_candidate
python -m tests.test_real_stage20_workout_templates
python -m tests.test_real_stage20_candidate
```

Expected: 11 synthetic template tests; prior candidate regression unchanged. Real diagnostic prints per-template availability and uses only registered profile reads, synthetic decisions. No live LLM or remote mutations. Tests not executed by assistant per AGENTS.md. Keep all tests. Rollback: restore coach_features.py, remove only newly added files in this archive. Roadmap estimate unchanged pending acceptance. Remaining work includes settings, goals, adaptation, concurrency, calendar write and end-to-end acceptance. No claim of full Candidate 2.
