# HANDOFF (coldlab)
DONE: all five phases, derived by harness/phases.py; CI fails if the README block is stale.
DONE: python -m harness.run provisions, runs lab.md steps, asserts, tears down, verifies, records. Three real passes, one from CI.
DONE: cost measured, AWS ~$0.00003 a run vs $0.051 of CI time; wall clock is the constraint.
DONE: health page (harness/site.py, pages.yml) with "What happened" notes from health/notes.json.
DONE: publishing by version (harness/publish.py): promote after 3 consecutive passes on that exact content, rollback recorded.
DONE: learner sandbox (learner-role.yaml, lab/sqs-retry/sandbox.yaml, harness/sandbox.py via the IAM policy simulator); RUNBOOK Step 13.
DONE: identifiers scrubbed from repo and history; account number is a placeholder; setup is portable (no Mac or personal paths).
OPEN: redrive tolerance WAIT at 9 observations over 7 days (10 needed); spread 25% of median, under the 50% retire line. The next nightly decides; scheduled report 2026-12-02 02:00 UTC.
OPEN: receive count across a redrive is not determinate (5, then 4, 4, 4); advisory retired, the floor gates.
OPEN: no cold-start test of this repo, the thing it preaches.
OPEN: warm stack would cut the dominant cost but delete the teardown check that found the stale tag index; deliberately unresolved.
FINDING: CDK's CloudFormation execution role is AdministratorAccess; the learner boundary does not cover the deployer.
NEXT (John): push 59f1ad4 and d7c5678; confirm Pages is on (Source: GitHub Actions).
NEXT (John): deploy the coldlab-learner stack, then python -m harness.sandbox (RUNBOOK Step 13).
NEXT: first promotion is on record (e8f67309ee66, 2026-11-27); run the learner sandbox check (RUNBOOK Step 13) so fieldguide can mark sandbox-guardrails full.
WHY: seven claims rotted in a day (phase status, figure list, prompt, two medians, a comment, a hand scrub); each is now generated or deleted.
WALKTHROUGH (2026-12-09): WALKTHROUGH.md tours one nightly run in 9 stops; harness/tests/test_walkthrough.py fails if an excerpt moves off its linked line. README count 186.
FIXED (2026-11-30): test_the_real_record_says_wait pinned the record's state and, run at the start of the nightly, failed it (run 46527683547) so no lab ran; now checks the rule. Safety teardown only runs once credentials were configured.
ATTRIBUTION (2026-11-30): .githooks/commit-msg strips AI co-author trailers (core.hooksPath set in this clone; set it in any new clone); test_no_ai_attribution fails CI on any offending commit (full-history checkout).
