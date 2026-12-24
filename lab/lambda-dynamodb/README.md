# Lambda and DynamoDB lab

A sixty-minute lab: a DynamoDB table, two Lambda functions, a deliberate
`AccessDenied` fixed with a one-action policy, and a conditional write that
stops a retry from overwriting data. The lab itself is [`lab.md`](lab.md).

**Status: published, and run nightly.** Three consecutive passes against
version `6a402782293a` on 2026-12-09 promoted it to learners, after three
earlier runs failed by giving up too soon on a new IAM permission. In every
passing run so far that permission took between 314 and 318 seconds to reach
the function.

| File | What it is |
|---|---|
| `lab.md` | The lab. The harness runs its commands verbatim. |
| `add_task.py`, `list_tasks.py` | The learner's starter functions. |
| `apply_safe_write.py` | Applies, and prints, the conditional-write change in task 6. |
| `infra/` | The stack: the table, the two roles and their boundary. |
| `expected.yaml` | What each objective should observe. |
| `sandbox.yaml` | What a learner must and must never be able to do. |

Run it: `python -m harness.run --lab lambda-dynamodb`. The "Lab health
(lambda-dynamodb)" workflow runs it nightly at 09:47 UTC and can be started by
hand.

## Health

<!-- health:start -->
- Runs: **22**
- Pass rate: **86%** (19 of 22)
- Median duration: **495s**
- Checks that have both passed and failed: `objective.conditional_write`, `objective.least_privilege_fix`, `run.completed`

Generated from [`../../health/lambda-dynamodb/health.jsonl`](../../health/lambda-dynamodb/health.jsonl) by `python -m harness.report`. Full table in [`../../health/lambda-dynamodb/HEALTH.md`](../../health/lambda-dynamodb/HEALTH.md).
<!-- health:end -->
