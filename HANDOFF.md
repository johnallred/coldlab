# HANDOFF (coldlab)
DONE: all five phases, derived by harness/phases.py; CI fails if the README block is stale.
DONE: python -m harness.run provisions, runs lab.md steps, asserts, tears down, verifies, records. Three real passes, one from CI.
DONE: cost measured, AWS ~$0.00003 a run vs $0.051 of CI time; wall clock is the constraint.
DONE: health page (harness/site.py, pages.yml) with "What happened" notes from health/notes.json.
DONE: publishing by version (harness/publish.py): promote after 3 consecutive passes on that exact content, rollback recorded.
DONE: learner sandbox (learner-role.yaml, lab/sqs-retry/sandbox.yaml, harness/sandbox.py via the IAM policy simulator); RUNBOOK Step 13.
DONE (2026-12-09): lab/lambda-dynamodb built: table + writer/reader roles with a boundary (ColdlabLambdaDdb), CLI steps, 5 objective checks, sandbox.yaml (31 lines), learner-role-lambda-dynamodb.yaml, harness/labrun.py + harness/labs/; sqs-retry path untouched.
FOUND (2026-12-09): runs 1-3 failed at 180s waiting for the Query grant; 4 passes since, grant waits 314/318/316/315s. So tight it looks like a ~5 min cache timeout, not random propagation (observation, unconfirmed). Wait limit 600s.
DONE: identifiers scrubbed from repo and history; account number is a placeholder; setup is portable (no Mac or personal paths).
OPEN: redrive tolerance WAIT at 9 observations over 7 days (10 needed); spread 25% of median, under the 50% retire line. The next nightly decides; scheduled report 2026-12-02 02:00 UTC.
OPEN: receive count across a redrive is not determinate (5, then 4, 4, 4); advisory retired, the floor gates.
OPEN: no cold-start test of this repo, the thing it preaches.
OPEN: warm stack would cut the dominant cost but delete the teardown check that found the stale tag index; deliberately unresolved.
FINDING: CDK's CloudFormation execution role is AdministratorAccess; the learner boundary does not cover the deployer.
DONE (2026-12-09): lambda-dynamodb 3 passes on 6a402782293a, promoted to published/; workflow now nightly 09:47 UTC (SQS lab 09:17, same concurrency group). NEXT (John): push. Watch grant wait; raise limit if it nears 600s.
DONE (2026-12-09): coldlab-learner-ddb deployed; sandbox check 31 of 31 hold (5 escalation routes explicitDeny), plus the known RISK deployer finding. coldlab-learner (Step 13) still to check.
DOCS (2026-12-09): README, RUNBOOK (Step 12 now 3 policies; Step 14 rewritten; 2 troubleshooting entries) and WALKTHROUGH (Stop 10 expanded) describe both labs. Health page has a section per lab (harness/site.LABS) and rebuilds after either lab's run; notes for lambda-dynamodb's 4 first runs. README count 223.
FIXED (2026-11-30): test_the_real_record_says_wait pinned the record's state and, run at the start of the nightly, failed it (run 46527683547) so no lab ran; now checks the rule. Safety teardown only runs once credentials were configured.
ATTRIBUTION (2026-11-30): .githooks/commit-msg strips AI co-author trailers (core.hooksPath set in this clone; set it in any new clone); test_no_ai_attribution fails CI on any offending commit (full-history checkout).
