# Lambda and DynamoDB lab

A sixty-minute lab: a DynamoDB table, two Lambda functions, a deliberate
`AccessDenied` fixed with a one-action policy, and a conditional write that
stops a retry from overwriting data. The lab itself is [`lab.md`](lab.md).

**Status: not yet run in AWS.** Every expected value in
[`expected.yaml`](expected.yaml) is derived, not measured. The harness tests
it offline against a fake; the first real run is what will say whether it
works.

| File | What it is |
|---|---|
| `lab.md` | The lab. The harness runs its commands verbatim. |
| `add_task.py`, `list_tasks.py` | The learner's starter functions. |
| `apply_safe_write.py` | Applies, and prints, the conditional-write change in task 6. |
| `infra/` | The stack: the table, the two roles and their boundary. |
| `expected.yaml` | What each objective should observe. |
| `sandbox.yaml` | What a learner must and must never be able to do. |

Run it: `python -m harness.run --lab lambda-dynamodb`, or start the "Lab
health (lambda-dynamodb)" workflow by hand. It joins the nightly schedule
after three passing runs against one version.

## Health

<!-- health:start -->
- Runs: **1**
- Pass rate: **0%** (0 of 1)
- Median duration: **335s**
- No check has both passed and failed

Generated from [`../../health/lambda-dynamodb/health.jsonl`](../../health/lambda-dynamodb/health.jsonl) by `python -m harness.report`. Full table in [`../../health/lambda-dynamodb/HEALTH.md`](../../health/lambda-dynamodb/HEALTH.md).
<!-- health:end -->
