"""The Lambda and DynamoDB lab: what the generic runner needs to know about it.

`harness/labrun.py` runs the lab document's commands and hands each step's
output here. This module says which stack outputs the lab reads, which
conditions it can poll, what to observe that a step's own output does not
show, what each objective means as a check, and how to clean up the
resources a learner creates outside the stack.

Each objective in `lab.md` is one gating check, named `objective.<key>` after
its entry in `expected.yaml`, so a failed run says which learning objective
broke rather than which command did.

Every check reads a step by its `# step:` name in `lab.md`. Renaming a step
there without renaming it here fails `test_lab_lambda_dynamodb`, not a nightly
run.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from harness.checks import Check
from harness.steps import LAB_CONDITIONS, Step

LAB = "lambda-dynamodb"
STACK = "ColdlabLambdaDdb"
OUTPUTS = ("TableName", "TableArn", "WriterRoleArn", "ReaderRoleArn", "ReaderRoleName")

#: Copied into the run's working directory, where the steps write their zips
#: and response files, so a run never edits the repository's starter code.
WORKFILES = ("add_task.py", "list_tasks.py", "apply_safe_write.py")

FUNCTIONS = ("add-task", "list-tasks")
POLICY = "AllowQuery"

# Step names, as written after `# step:` in lab.md.
QUERY = "count the user's tasks"
ADD_INVOKE = "add a task through the function"
ADD_RESULT = "read what add-task returned"
LIST_DENIED = "list tasks before the fix"
LIST_DENIED_RESULT = "read what list-tasks returned"
LOG_SEARCH = "find the error in the log"
GRANT = "allow the reader role to query the table"
LIST_ALLOWED = "list tasks after the fix"
LIST_RESULT = "read the task list"
REPEAT_RESULT = "read the result of the repeated add"
SAFE_REPEAT_RESULT = "read the duplicate result"
SAFE_NEW_RESULT = "read the new task result"

STEP_NAMES = (QUERY, ADD_INVOKE, ADD_RESULT, LIST_DENIED, LIST_DENIED_RESULT,
              LOG_SEARCH, GRANT, LIST_ALLOWED, LIST_RESULT, REPEAT_RESULT,
              SAFE_REPEAT_RESULT, SAFE_NEW_RESULT)


def env(outputs: dict, region: str) -> dict:
    """The variables the lab document tells a learner to export."""
    return {"REGION": region, "PREFIX": STACK,
            "TABLE": outputs["TableName"], "TABLE_ARN": outputs["TableArn"],
            "WRITER_ROLE": outputs["WriterRoleArn"],
            "READER_ROLE": outputs["ReaderRoleArn"],
            "READER_ROLE_NAME": outputs["ReaderRoleName"]}


def _json(text: str):
    try:
        return json.loads(text) if text and text.strip() else {}
    except json.JSONDecodeError:
        return {}


# --- conditions -------------------------------------------------------------

def conditions(run, env: dict, region: str, workdir: str,
               notes: dict | None = None) -> dict:
    """Pollable conditions. Each returns something truthy once it holds.

    `notes` keeps the last thing each condition saw. The first real run timed
    out waiting for the grant to take effect and recorded only "False", with
    the function's reply discarded and its log group deleted by cleanup, so
    the cause could not be read from anything the run kept.
    """
    notes = notes if notes is not None else {}
    log_group = f"/aws/lambda/{env['PREFIX']}-list-tasks"

    def list_error_logged():
        result = run(f"aws logs filter-log-events --region {region} "
                     f'--log-group-name "{log_group}" '
                     "--filter-pattern AccessDeniedException "
                     '--query "length(events)"')
        notes["list_error_logged"] = {"exit": result.returncode,
                                      "stdout": result.stdout.strip()[:200],
                                      "stderr": result.stderr.strip()[:500]}
        # A missing log group exits non-zero: not yet, rather than an error.
        return result.ok and _int(result.stdout) > 0 and _int(result.stdout)

    def list_tasks_allowed():
        # The probe invokes the function the way the next step will. IAM is
        # eventually consistent, so a refusal here means "not yet".
        result = run(f"aws lambda invoke --region {region} "
                     f'--function-name "{env["PREFIX"]}-list-tasks" '
                     "--cli-binary-format raw-in-base64-out "
                     """--payload '{"userId":"u1"}' probe.json""", cwd=workdir)
        try:
            reply = (Path(workdir) / "probe.json").read_text(encoding="utf-8")
        except OSError:
            reply = ""
        notes["list_tasks_allowed"] = {"exit": result.returncode,
                                       "invoke": result.stdout.strip()[:500],
                                       "stderr": result.stderr.strip()[:500],
                                       "reply": reply.strip()[:1000]}
        return result.ok and "FunctionError" not in _json(result.stdout)

    table = {"list_error_logged": list_error_logged,
             "list_tasks_allowed": list_tasks_allowed}
    assert set(table) == set(LAB_CONDITIONS[LAB]), (
        f"condition table {sorted(table)} does not match "
        f"LAB_CONDITIONS[{LAB!r}] {sorted(LAB_CONDITIONS[LAB])}")
    return table


def _int(text: str) -> int:
    try:
        return int(text.strip())
    except (ValueError, AttributeError):
        return 0


# --- diagnosis when a wait times out ------------------------------------------

def diagnose(run, env: dict, region: str, condition: str) -> dict:
    """Ask IAM and Lambda directly why a condition never held.

    Added after three runs in which the reader role held exactly the right
    Query policy and the function was still refused with "no identity-based
    policy allows". These are the questions that separate the explanations:
    does IAM's own simulator allow the call, which policies does the role
    really carry, which role does the function really use, and has its last
    update finished.
    """
    if condition != "list_tasks_allowed":
        return {}
    role, table = env["READER_ROLE_NAME"], env["TABLE_ARN"]
    account = table.split(":")[4]
    partition = table.split(":")[1]
    probes = {
        "simulate": (f"aws iam simulate-principal-policy --policy-source-arn "
                     f"arn:{partition}:iam::{account}:role/{role} "
                     f"--action-names dynamodb:Query --resource-arns {table} "
                     "--query \"EvaluationResults[0].[EvalDecision, "
                     "MatchedStatements[].SourcePolicyId, "
                     "PermissionsBoundaryDecisionDetail.AllowedByPermissionsBoundary]\" "
                     "--output json"),
        "inline_policies": f"aws iam list-role-policies --role-name {role} --output json",
        "role": (f"aws iam get-role --role-name {role} --query "
                 "\"Role.[Arn, PermissionsBoundary.PermissionsBoundaryArn]\" --output json"),
        "function": (f"aws lambda get-function-configuration --region {region} "
                     f"--function-name {env['PREFIX']}-list-tasks --query "
                     "\"[Role, LastUpdateStatus, Description, LastModified]\" --output json"),
    }
    found = {}
    for name, command in probes.items():
        result = run(command)
        found[name] = (result.stdout.strip() if result.ok
                       else f"exit {result.returncode}: {result.stderr.strip()[:300]}")
    return found


# --- observations beyond a step's own output ---------------------------------

def observe_after(run, env: dict, region: str, step_name: str) -> dict:
    """Read back what a step changed, rather than trusting the step's exit.

    After the grant: the policy as IAM stores it, so the check is about what
    the learner's account now allows. After the duplicate: the stored item,
    so the check sees that the title was not replaced, which the function's
    own "duplicate" reply does not prove.
    """
    if step_name == GRANT:
        result = run(f"aws iam get-role-policy --role-name {env['READER_ROLE_NAME']} "
                     f"--policy-name {POLICY}")
        return {"policy": _json(result.stdout).get("PolicyDocument", {})}
    if step_name == SAFE_REPEAT_RESULT:
        result = run(f"aws dynamodb get-item --region {region} "
                     f"--table-name {env['TABLE']} "
                     """--key '{"userId":{"S":"u1"},"taskId":{"S":"t3"}}'""")
        item = _json(result.stdout).get("Item", {})
        return {"stored_title": item.get("title", {}).get("S")}
    return {}


# --- checks -----------------------------------------------------------------

def _statements(policy) -> list[dict]:
    if isinstance(policy, str):  # some CLI versions return it URL-encoded JSON
        from urllib.parse import unquote
        policy = _json(unquote(policy))
    statements = (policy or {}).get("Statement", [])
    return statements if isinstance(statements, list) else [statements]


def _listed(value) -> list:
    return value if isinstance(value, list) else [value]


def checks(expected: dict, obs: dict) -> list[Check]:
    """One gating check per objective.

    `obs["stdout"]` maps step names to what each printed; a step the run never
    reached is missing, and its objective fails as "not reached" rather than
    raising. `obs["observed"]` holds `observe_after` results.
    """
    out, spec = obs.get("stdout", {}), expected["objectives"]
    seen = obs.get("observed", {})

    def objective(key: str, problems: list[str], actual) -> Check:
        return Check(f"objective.{key}", not problems,
                     "as in expected.yaml", problems or actual)

    def needs(*names):
        return [f"not reached: {n!r}" for n in names if n not in out]

    result = []

    # 1. store and read
    s = spec["store_and_read"]
    problems = needs(QUERY)
    count = _json(out.get(QUERY, "")).get("Count")
    if not problems and count != s["query_count"]:
        problems.append(f"query Count {count}, expected {s['query_count']}")
    result.append(objective("store_and_read", problems, {"Count": count}))

    # 2. a function that writes
    s = spec["function_writes"]
    problems = needs(ADD_INVOKE, ADD_RESULT)
    invoke, reply = _json(out.get(ADD_INVOKE, "")), _json(out.get(ADD_RESULT, ""))
    if not problems:
        if invoke.get("FunctionError") != s["function_error"]:
            problems.append(f"FunctionError {invoke.get('FunctionError')!r}")
        if reply.get("status") != s["status"]:
            problems.append(f"status {reply.get('status')!r}, expected {s['status']!r}")
    result.append(objective("function_writes", problems, reply))

    # 3. diagnose the AccessDenied
    s = spec["diagnose_access_denied"]
    problems = needs(LIST_DENIED, LIST_DENIED_RESULT, LOG_SEARCH)
    invoke = _json(out.get(LIST_DENIED, ""))
    logged = _int(out.get(LOG_SEARCH, ""))
    if not problems:
        if invoke.get("FunctionError") != s["function_error"]:
            problems.append(f"FunctionError {invoke.get('FunctionError')!r}, "
                            f"expected {s['function_error']!r}: the lab's "
                            "deliberate failure did not happen")
        if s["message_contains"] not in out.get(LIST_DENIED_RESULT, ""):
            problems.append(f"response does not mention {s['message_contains']}")
        if logged < s["log_events_at_least"]:
            problems.append(f"{logged} matching log events")
    result.append(objective("diagnose_access_denied", problems,
                            {"FunctionError": invoke.get("FunctionError"),
                             "log_events": logged}))

    # 4. least privilege
    s = spec["least_privilege_fix"]
    problems = needs(GRANT, LIST_ALLOWED, LIST_RESULT)
    invoke, reply = _json(out.get(LIST_ALLOWED, "")), _json(out.get(LIST_RESULT, ""))
    statements = _statements(seen.get(GRANT, {}).get("policy"))
    actions = sorted({a for st in statements if st.get("Effect") == "Allow"
                      for a in _listed(st.get("Action", []))})
    resources = {r for st in statements for r in _listed(st.get("Resource", []))}
    if not problems:
        if "FunctionError" in invoke:
            problems.append(f"still failing after the grant: {invoke['FunctionError']}")
        if reply.get("count") != s["count"] or reply.get("taskIds") != s["task_ids"]:
            problems.append(f"listed {reply}, expected {s['count']} tasks {s['task_ids']}")
        if actions != sorted(s["policy_actions"]):
            problems.append(f"policy allows {actions}, expected {s['policy_actions']}")
        if len(resources) != s["policy_resources"] or any("*" in r for r in resources):
            problems.append(f"policy resources {sorted(resources)}: expected one "
                            "table ARN and no wildcard")
    result.append(objective("least_privilege_fix", problems,
                            {"actions": actions, "resources": sorted(resources),
                             "listed": reply}))

    # 5. conditional write
    s = spec["conditional_write"]
    problems = needs(REPEAT_RESULT, SAFE_REPEAT_RESULT, SAFE_NEW_RESULT)
    statuses = {name: _json(out.get(name, "")).get("status")
                for name in (REPEAT_RESULT, SAFE_REPEAT_RESULT, SAFE_NEW_RESULT)}
    title = seen.get(SAFE_REPEAT_RESULT, {}).get("stored_title")
    if not problems:
        for name, want in ((REPEAT_RESULT, s["starter_repeat_status"]),
                           (SAFE_REPEAT_RESULT, s["safe_repeat_status"]),
                           (SAFE_NEW_RESULT, s["safe_new_status"])):
            if statuses[name] != want:
                problems.append(f"{name!r}: status {statuses[name]!r}, expected {want!r}")
        if title != s["stored_title"]:
            problems.append(f"stored title {title!r}, expected {s['stored_title']!r}: "
                            "the duplicate write was not refused")
    result.append(objective("conditional_write", problems,
                            {"statuses": list(statuses.values()), "stored_title": title}))
    return result


# --- validation of the lab document -----------------------------------------

def validate(steps: list[Step]) -> list[str]:
    """Rules for this lab's document, on top of the ones every lab shares."""
    problems: list[str] = []
    runnable = [s for s in steps if s.command]
    names = {s.name for s in steps}

    for name in STEP_NAMES:
        if name not in names:
            problems.append(f"no step named {name!r}; an objective check reads it")

    for step in runnable:
        command = step.command
        if command.startswith("aws ") and not command.startswith("aws iam ") \
                and '--region "$REGION"' not in command:
            problems.append(
                f"step {step.name!r} does not pass --region \"$REGION\". A learner "
                "whose default region differs would create the function in one "
                "region and look for it in another.")
        if "lambda create-function" in command and '"coldlab:managed":"true"' not in command:
            problems.append(
                f"step {step.name!r} creates a function without the coldlab:managed "
                "tag, so a leaked function would be invisible to the teardown check.")
        if "lambda invoke" in command and not re.search(r"\s\S+\.json$", command):
            problems.append(
                f"step {step.name!r} invokes without writing the response to a .json "
                "file, so the function's reply is not checked.")

    # AWS's Lambda guide: after adding a permission, update the function so
    # its running instances, which hold outdated credentials, are replaced.
    # Necessary per the docs; three real runs show it is not sufficient on
    # its own within three minutes, and the cause is still open.
    position = {s.name: i for i, s in enumerate(steps)}
    for grant in (s for s in runnable if "put-role-policy" in s.command):
        later = [s for s in steps[position[grant.name] + 1:] if s.command]
        refresh = next((i for i, s in enumerate(later)
                        if "update-function-configuration" in s.command
                        and "list-tasks" in s.command), None)
        invoke = next((i for i, s in enumerate(later)
                       if "lambda invoke" in s.command and "list-tasks" in s.command), None)
        if refresh is None or (invoke is not None and invoke < refresh):
            problems.append(
                f"step {grant.name!r} grants a permission but list-tasks is not "
                "updated before its next invocation, so its running instances "
                "keep the old credentials.")

    grants = [s for s in runnable if "put-role-policy" in s.command]
    if len(grants) != 1:
        problems.append(f"expected exactly one put-role-policy step, found {len(grants)}")
    for step in grants:
        if '"Resource":"*"' in step.command.replace(" ", "") or "dynamodb:*" in step.command:
            problems.append(f"step {step.name!r} grants a wildcard; the lab teaches one "
                            "action on one table")
    return problems


# --- cleanup the stack does not do ------------------------------------------

def cleanup(run, env: dict, region: str) -> list[str]:
    """Delete what a learner creates outside the stack, ignoring absence.

    Runs before `cdk destroy` whether or not the lab's own cleanup steps ran,
    because a run that aborted half way left them behind, and the inline
    policy in particular makes CloudFormation's role deletion fail.
    """
    prefix, done = env["PREFIX"], []
    commands = [f"aws lambda delete-function --region {region} --function-name {prefix}-{f}"
                for f in FUNCTIONS]
    commands.append(f"aws iam delete-role-policy --role-name {env['READER_ROLE_NAME']} "
                    f"--policy-name {POLICY}")
    commands += [f"aws logs delete-log-group --region {region} "
                 f"--log-group-name /aws/lambda/{prefix}-{f}" for f in FUNCTIONS]
    for command in commands:
        if run(command).ok:
            done.append(command)
    return done
