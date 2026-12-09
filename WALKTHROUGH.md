# A walkthrough of the code

This is a guided tour of how coldlab works, for someone who has opened the
repository and wants to know where to look first. It does not cover every
file. It stops at the files that carry the design and, in each one, at the few
lines that show how it works.

Every code excerpt below is copied from the file it names, and the link takes
you to the line where it starts. `harness/tests/test_walkthrough.py` checks
each excerpt against its file and line, so if the code moves, the test fails
until this tour is updated.

## How coldlab works, in one paragraph

coldlab tests hands-on AWS labs the way a student would meet them. There are
two, one on SQS retries and one on Lambda with DynamoDB, and the tour follows
the first, then shows what the second added. The lab is a
Markdown document of instructions with shell commands in it. Every night, a
GitHub Actions workflow deploys the lab's infrastructure into a real AWS
account with CDK, pulls the commands out of the lab document and runs them,
checks that the results match what the lab promises, tears everything down,
and then asks AWS directly whether anything survived. Each run is appended to a
health record. When the record shows three passing runs in a row on the same
version of the lab, that version is copied to `published/` for learners.

Each lab runs that way every night: the SQS lab at 09:17 UTC and the Lambda
and DynamoDB lab thirty minutes later.

## The folders

```text
lab/sqs-retry/         the lab itself
lab/lambda-dynamodb/   a second lab, with its own stack in infra/, run nightly
  lab.md               the instructions a student follows
  expected.yaml        the results the lab promises, as measured
  sandbox.yaml         what a learner must and must not be able to do
infra/                 the CDK app that deploys the lab's resources
harness/               the Python that runs, checks and records a lab
  extract.py           pulls the steps out of lab.md
  run.py               deploy, run the steps, check, tear down, record
  labrun.py            the same loop for any other lab, driven by harness/labs/
  checks.py            the assertions, as pure functions
  arns.py              asking each service whether a tagged resource is gone
  publish.py           promoting a lab version to learners on evidence
  tests/               unit tests, runnable with no AWS account
health/                the record: health.jsonl and the generated HEALTH.md
published/             frozen copies of the lab that learners get
bootstrap/             one-time account setup: CI role, budget, learner role
.github/workflows/     the nightly runs (one per lab), the harness tests, the Pages site
```

The tour follows one nightly run of the SQS lab from start to finish, then
Stop 10 shows the second lab.

## Stop 1: the lab is the test

Open `lab/sqs-retry/lab.md`. It reads as ordinary lab instructions, with one
difference: some code blocks carry comments that the harness reads. This block
sends the message the first half of the lab is about:

[`lab/sqs-retry/lab.md`, line 65](lab/sqs-retry/lab.md#L65)

```bash
# step: send the message that always fails
aws sqs send-message --region "$REGION" --queue-url "$Q" --message-body '{"file":"invoice-8812.csv","fail_until":99}'
```

The `# step:` comment names the step. A student who copies the block runs it
unchanged, because to the shell it is only a comment. Further down, a block
tells the student to wait and tells the harness what to wait for:

[`lab/sqs-retry/lab.md`, line 112](lab/sqs-retry/lab.md#L112)

```bash
# step: wait for the redrive to the dead-letter queue
# harness waits for: dlq_has_message (timeout 420s)
sleep 150
```

The student sleeps; the harness polls the dead-letter queue until a message
arrives, so a slow night is not reported as a broken lab.

## Stop 2: pulling the steps out of the document

`harness/extract.py` turns those blocks into steps. Its docstring is the
argument of the whole project:

[`harness/extract.py`, line 3](harness/extract.py#L3)

```python
This is the whole argument of the project in one module. The harness does not
hold its own copy of the lab's commands: it reads the text a student is told to
type and runs that. So the lab document and the thing being tested cannot drift
apart, because they are the same text. A lab that quietly stops matching its
instructions still passes every test you would normally write, and that is the
failure this prevents.
```

The rules are strict on purpose. A block the harness runs must hold exactly one
command, because the harness reads that command's output:

[`harness/extract.py`, line 152](harness/extract.py#L152)

```python
    if len(block.commands) != 1:
        raise ExtractionError(
            f"{block.where}: a runnable block must hold exactly one command, "
            f"found {len(block.commands)}. Split it, or mark the block with "
            "'# not run by the harness: <why>'. The harness parses one "
            "command's output per step."
        )
```

Every exception a lab author takes, such as skipping a block, needs a stated
reason after the directive, so an exception cannot quietly become permanent.

## Stop 3: what the lab promises

`lab/sqs-retry/expected.yaml` holds the results the lab claims, and its header
says where they came from:

[`lab/sqs-retry/expected.yaml`, line 3](lab/sqs-retry/expected.yaml#L3)

```yaml
# Every value tagged `measured` was read off a real run of ColdlabSqsRetry in
# us-east-2 on 2026-11-19. Values tagged `derived` follow from a measured one
# by arithmetic that is stated here so it can be checked. Nothing in this file
# was inferred from reading the CDK stack, because the first hand run of this
# lab proved twice over that the template does not predict the behaviour.
```

The expectations were measured rather than read off the infrastructure code,
because the first hand run showed the code did not predict the behavior.

## Stop 4: one run, start to finish

`harness/run.py` is the entry point, `python -m harness.run`. Read `main` from
the top. It deploys the stack, then gives the lab's commands the same four
variables the lab tells a student to export:

[`harness/run.py`, line 228](harness/run.py#L228)

```python
        env = {"REGION": args.region,
               "Q": outputs["QueueUrl"], "DLQ": outputs["DeadLetterUrl"],
               "BUCKET": outputs["LandingBucket"]}
```

The teardown is in a `finally` block, so it runs even when a step fails, and it
does not trust `cdk destroy` to report success. It looks for survivors:

[`harness/run.py`, line 253](harness/run.py#L253)

```python
            teardown_obs = {
                "stack_exists": stack_exists(args.stack, args.region),
                "tagged": resolve_tagged(args.region, args.tag_key),
            }
```

At the end, the run is written to the record, including the version of the lab
it tested:

[`harness/run.py`, line 287](harness/run.py#L287)

```python
        # The content this run tested. Evidence for publishing is counted per
        # version, so a pass of last week's lab says nothing about today's.
        "lab_version": publish.lab_version(ROOT, args.lab),
```

## Stop 5: the assertions

`harness/checks.py` holds the checks as pure functions over what the run
measured. They need no AWS account, so they are the part that is unit tested.
The teardown check shows the standard the project holds itself to:

[`harness/checks.py`, line 188](harness/checks.py#L188)

```python
    checks.append(Check(
        "teardown.all_tagged_resolved",
        not unresolved,
        "every tagged ARN resolvable", unresolved,
        note="An ARN no resolver in harness/arns.py understands. Counted as a "
             "failure because 'I could not check' is not 'it is gone'. Fix by "
             "adding a resolver, not by lowering the bar.",
    ))
```

Checks are either gating, which decide the exit code, or advisory, which are
recorded every run but do not fail it until enough runs show they are stable:

[`harness/checks.py`, line 200](harness/checks.py#L200)

```python
def verdict(checks: list[Check]) -> tuple[bool, list[Check]]:
    """(passed, failures). Only gating checks decide the exit code."""
    failures = [c for c in checks if not c.ok]
    passed = not any(c.gating for c in failures)
    return passed, failures
```

## Stop 6: is it really gone?

`harness/arns.py` exists because of a finding on the first real teardown,
which its docstring records:

[`harness/arns.py`, line 3](harness/arns.py#L3)

```python
The whole reason this module exists: on the first real teardown of this lab,
`resourcegroupstaggingapi get-resources` listed a Lambda event source mapping
after CloudFormation had reported the stack gone. Asked directly, Lambda said
the resource did not exist. The index was stale.
```

So the tag index is treated as a list of questions, and each tagged resource is
checked with the service that owns it. A resource that cannot be checked counts
as a failure, not as clean.

## Stop 7: publishing to learners on evidence

`harness/publish.py` decides what learners get. A version is a hash of the
files a learner uses, and a version is promoted only after three consecutive
passing runs on that exact content:

[`harness/publish.py`, line 52](harness/publish.py#L52)

```python
PROMOTE_AFTER = 3
```

The interesting part is what it advises when the published version starts
failing:

[`harness/publish.py`, line 141](harness/publish.py#L141)

```python
            if passed_before:
                state["advice"] = ("fix forward: the published version passed and then "
                                   "failed with unchanged content, so the environment "
                                   "changed and rolling back cannot help")
```

If a version passed before and now fails with the same content, the lab did not
change; AWS or the account did. Rolling back would not help, so the tool says
so. The current published version and its evidence are in
`published/sqs-retry/channels.json`.

## Stop 8: the nightly workflow

Open `.github/workflows/lab-health.yml`. It runs on a schedule with an AWS role
assumed through GitHub's OIDC, so no access key is stored anywhere
(`bootstrap/oidc-role.yaml` defines the role). The lab step is allowed to fail
so the record is still committed, and a safety teardown covers the case the
harness's `finally` cannot, a killed process:

[`.github/workflows/lab-health.yml`, line 79](.github/workflows/lab-health.yml#L79)

```yaml
      - name: Safety teardown
        if: (failure() || cancelled()) && steps.creds.outcome == 'success'
        run: |
          cd infra
          cdk destroy --force || true
```

Then the promotion step runs on every night, and does nothing unless the
record has earned it:

[`.github/workflows/lab-health.yml`, line 90](.github/workflows/lab-health.yml#L90)

```yaml
      - name: Promote the lab if it has earned it
        if: always()
        run: python -m harness.publish promote --quiet-if-waiting
```

## Stop 9: the infrastructure

`infra/lab_stack.py` is the CDK stack: a queue, a dead-letter queue, two Lambda
functions and an S3 bucket, all tagged so the teardown check can find them. The
lab's central setting is a named constant with its reason:

[`infra/lab_stack.py`, line 20](infra/lab_stack.py#L20)

```python
#: The give-up rule. Low on purpose: a student should reach the dead-letter
#: queue inside a coffee break, not a working day.
MAX_RECEIVE_COUNT = 3
```

## Stop 10: a second lab

`lab/lambda-dynamodb/` is the second lab: learners create two Lambda
functions against a DynamoDB table, fix a deliberate `AccessDeniedException`
with a one-action policy, and add a conditional write. It has its own
infrastructure in `lab/lambda-dynamodb/infra/`, its own workflow, and its own
record in `health/lambda-dynamodb/`.

`run.py` keeps its own loop for the SQS lab and hands any other lab to
`harness/labrun.py`, which runs the same loop with the lab-specific parts in
`harness/labs/lambda_dynamodb.py`. That module turns each of the lab's
learning objectives into one check, so a failed run says which objective
broke:

[`harness/labs/lambda_dynamodb.py`, line 217](harness/labs/lambda_dynamodb.py#L217)

```python
    def objective(key: str, problems: list[str], actual) -> Check:
        return Check(f"objective.{key}", not problems,
                     "as in expected.yaml", problems or actual)
```

The lab's deliberate failure lives in its stack. The reader role may read one
item but not query, so the learner's first list function fails with
`AccessDeniedException`, and the lab's fix is one action on one table:

[`lab/lambda-dynamodb/infra/lab_stack.py`, line 80](lab/lambda-dynamodb/infra/lab_stack.py#L80)

```python
        # GetItem but not Query: the deliberate failure in the lab's task 4.
        reader = function_role("reader", ["dynamodb:GetItem"])
```

This lab has learners create resources the stack does not own, so `cdk
destroy` alone would leave them behind. Before destroying, the loop asks the
lab's module to remove them, whether or not the lab's own cleanup steps ran:

[`harness/labrun.py`, line 181](harness/labrun.py#L181)

```python
            removed = module.cleanup(run, env, args.region)
            obs["cleanup_removed"] = len(removed)
```

The second lab's first three runs failed at the same wait, after the reader
role was granted `Query`, with exactly the right policy attached. The record
could not say why, so the loop now keeps what each wait last saw and, when one
times out, asks the lab's module to diagnose it:

[`harness/labrun.py`, line 101](harness/labrun.py#L101)

```python
                if hasattr(module, "diagnose"):
                    found = module.diagnose(run, env, region, step.wait_for)
                    if found:
                        notes[f"{step.wait_for}_diagnosis"] = found
```

The next run, given a longer wait, passed: the permission took about five
minutes to reach the function, and the earlier runs had stopped waiting at
three. The lab document now allows for it, and that wait is the clearest
example in this project of a test that was right about the outcome and wrong
about the time:

[`lab/lambda-dynamodb/lab.md`, line 241](lab/lambda-dynamodb/lab.md#L241)

```bash
# harness waits for: list_tasks_allowed (timeout 600s)
sleep 300
```

## Where to go next

- `RUNBOOK.md` walks through setting up your own copy, step by step.
- `README.md` shows the current phase table and the SQS lab's health, both
  generated from the record rather than typed.
  `lab/lambda-dynamodb/README.md` shows the second lab's.
- `Ten findings from building coldlab.md` collects what the real runs taught.
- `harness/tests/` runs everything in this tour that does not need AWS:
  `python -m unittest discover -s harness/tests -t .`
