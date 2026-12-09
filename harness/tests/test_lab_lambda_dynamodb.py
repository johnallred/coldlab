"""The Lambda and DynamoDB lab: its document, its checks, its loop and its sandbox.

All offline. The fake below keeps state the way the services would: a table,
two functions, one inline policy, and whether the add-task code has the
conditional write. That lets the tests drive the whole lab, including its
deliberate AccessDenied and the duplicate the conditional write refuses.

None of this is evidence that the lab works in AWS. It is evidence that the
harness would notice if it did not.
"""

import fnmatch
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

import yaml

from harness import arns, extract, labrun, publish, report, run as runner, sandbox
from harness.labs import lambda_dynamodb as lab
from harness.shell import Result
from harness.steps import Step, lab_document

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = yaml.safe_load((ROOT / "lab" / "lambda-dynamodb" / "expected.yaml").read_text())
TABLE_ARN = "arn:aws:dynamodb:us-east-2:1:table/ColdlabLambdaDdb-Tasks-ABC"
OUTPUTS = {"Stacks": [{"Outputs": [
    {"OutputKey": "TableName", "OutputValue": "ColdlabLambdaDdb-Tasks-ABC"},
    {"OutputKey": "TableArn", "OutputValue": TABLE_ARN},
    {"OutputKey": "WriterRoleArn", "OutputValue": "arn:aws:iam::1:role/ColdlabLambdaDdb-writer"},
    {"OutputKey": "ReaderRoleArn", "OutputValue": "arn:aws:iam::1:role/ColdlabLambdaDdb-reader"},
    {"OutputKey": "ReaderRoleName", "OutputValue": "ColdlabLambdaDdb-reader"},
]}]}


class FakeAws:
    """The services the lab touches, with just enough state to be honest."""

    def __init__(self, *, grant_wildcard=False, safe_write_works=True,
                 never_logs=False, deploy_ok=True, leak=False):
        self.commands, self.cwds = [], []
        self.items = {}
        self.functions = set()
        self.policy = None
        self.safe = False
        self.destroyed = False
        self.grant_wildcard = grant_wildcard
        self.safe_write_works = safe_write_works
        self.never_logs = never_logs
        self.deploy_ok = deploy_ok
        self.leak = leak
        self.denied_invocations = 0
        self.deleted_groups = set()
        self.pending_policy = None

    def __call__(self, command, cwd=None, env=None, timeout=600, check=False):
        self.commands.append(command)
        self.cwds.append(cwd)
        env = env or {}
        # The shell would expand these; the fake does just enough of it.
        for name in ("PREFIX", "READER_ROLE_NAME", "TABLE_ARN"):
            command = command.replace(f"${name}", env.get(name, f"${name}"))

        def ok(stdout=""):
            return Result(command, 0, stdout, "")

        def fail(stderr="not found"):
            if check:
                raise RuntimeError(f"command failed: {command}")
            return Result(command, 254, "", stderr)

        def payload():
            return json.loads(command.split("--payload '")[1].split("'")[0])

        def write(name, body):
            if cwd:
                (Path(cwd) / name).write_text(json.dumps(body))
            self.files[name] = json.dumps(body)

        if not hasattr(self, "files"):
            self.files = {}

        if command.startswith("cdk deploy"):
            return ok() if self.deploy_ok else fail("bootstrap version check failed")
        if command.startswith("cdk destroy"):
            self.destroyed = True
            return ok()
        if "describe-stacks" in command:
            return fail() if self.destroyed else ok(json.dumps(OUTPUTS))
        if "dynamodb put-item" in command:
            item = json.loads(command.split("--item '")[1].split("'")[0])
            self.items[(item["userId"]["S"], item["taskId"]["S"])] = item["title"]["S"]
            return ok()
        if "dynamodb query" in command:
            return ok(json.dumps({"Count": sum(1 for k in self.items if k[0] == "u1")}))
        if "dynamodb get-item" in command:
            title = self.items.get(("u1", "t3"))
            return ok(json.dumps({"Item": {"title": {"S": title}}} if title else {}))
        if "python3 -m zipfile" in command or "python3 apply_safe_write.py" in command:
            if "apply_safe_write" in command:
                self.safe = self.safe_write_works
            return ok()
        if "create-function" in command:
            self.functions.add(command.split("--function-name ")[1].split()[0].strip('"'))
            return ok("{}")
        if "lambda wait" in command or "update-function-code" in command:
            return ok("{}")
        if "update-function-configuration" in command:
            # What the docs say and the first real run showed: a grant reaches
            # list-tasks only when its running instances are replaced.
            if "list-tasks" in command and self.pending_policy:
                self.policy, self.pending_policy = self.pending_policy, None
            return ok("{}")
        if "lambda invoke" in command:
            out = command.split()[-1]
            if "list-tasks" in command:
                if self.policy is None:
                    self.denied_invocations += 1
                    write(out, {"errorMessage": "An error occurred "
                                "(AccessDeniedException) when calling the Query "
                                "operation", "errorType": "ClientError"})
                    return ok(json.dumps({"StatusCode": 200, "FunctionError": "Unhandled"}))
                ids = sorted(k[1] for k in self.items if k[0] == "u1")
                write(out, {"count": len(ids), "taskIds": ids})
                return ok(json.dumps({"StatusCode": 200}))
            event = payload()
            key = (event["userId"], event["taskId"])
            if self.safe and key in self.items:
                write(out, {"status": "duplicate", "taskId": event["taskId"]})
            else:
                self.items[key] = event["title"]
                write(out, {"status": "created", "taskId": event["taskId"]})
            return ok(json.dumps({"StatusCode": 200}))
        if command.startswith("cat "):
            return ok(self.files.get(command.split()[1], ""))
        if "filter-log-events" in command:
            if self.denied_invocations and not self.never_logs:
                return ok("1\n")
            return fail("ResourceNotFoundException")
        if "put-role-policy" in command:
            self.pending_policy = "AllowQuery"
            return ok()
        if "get-role-policy" in command:
            statement = ({"Effect": "Allow", "Action": "dynamodb:*", "Resource": "*"}
                         if self.grant_wildcard else
                         {"Effect": "Allow", "Action": "dynamodb:Query", "Resource": TABLE_ARN})
            return ok(json.dumps({"PolicyDocument": {"Version": "2012-10-17",
                                                     "Statement": [statement]}}))
        if "delete-role-policy" in command:
            had = self.policy or self.pending_policy
            self.policy = self.pending_policy = None
            return ok() if had else fail("NoSuchEntity")
        if "delete-function" in command:
            name = command.split("--function-name ")[1].split()[0].strip('"')
            if name in self.functions:
                self.functions.discard(name)
                return ok()
            return fail("ResourceNotFoundException")
        if "delete-log-group" in command:
            group = command.split()[-1].strip('"')
            if group in self.deleted_groups:
                return fail("ResourceNotFoundException")
            self.deleted_groups.add(group)
            return ok()
        if "simulate-principal-policy" in command:
            return ok('["implicitDeny", [], true]')
        if "list-role-policies" in command:
            return ok('{"PolicyNames": ["ReaderRoleDefaultPolicy", "AllowQuery"]}')
        if command.startswith("aws iam get-role "):
            return ok('["arn:aws:iam::1:role/ColdlabLambdaDdb-reader", "arn:aws:iam::1:policy/b"]')
        if "get-function-configuration" in command:
            return ok('["arn:aws:iam::1:role/ColdlabLambdaDdb-reader", "Successful"]')
        if "resourcegroupstaggingapi" in command:
            arn = "arn:aws:lambda:us-east-2:1:function:ColdlabLambdaDdb-add-task"
            return ok(json.dumps({"ResourceTagMappingList": [{"ResourceARN": arn}]}))
        if "lambda get-function" in command:
            return ok("{}") if self.leak else fail("ResourceNotFoundException")
        raise AssertionError(f"unexpected command: {command}")


def go(fake, extra=()):
    with tempfile.TemporaryDirectory() as tmp:
        readme = Path(tmp) / "README.md"
        readme.write_text(f"# lab\n\n{report.README_START}\n{report.README_END}\n")
        with mock.patch.object(labrun, "run", fake), \
             mock.patch("harness.shell.time.sleep", lambda s: None):
            code = runner.main(["--lab", "lambda-dynamodb", "--health-dir", tmp,
                                "--readme", str(readme), *extra])
        records = report.load_records(Path(tmp) / "health.jsonl")
        return code, records, readme.read_text()


def checks_of(record):
    return {c["name"]: c for c in record["checks"]}


class TheDocument(unittest.TestCase):
    def setUp(self):
        self.steps = extract.extract(lab_document("lambda-dynamodb"), lab="lambda-dynamodb")

    def test_extracts_cleanly(self):
        self.assertEqual(extract.validate(self.steps, "lambda-dynamodb"), [])

    def test_the_lab_is_inferred_from_the_folder(self):
        self.assertEqual(extract.lab_of(lab_document("lambda-dynamodb")), "lambda-dynamodb")
        self.assertEqual(len(extract.extract(lab_document("lambda-dynamodb"))), len(self.steps))

    def test_every_step_an_objective_reads_exists(self):
        names = {s.name for s in self.steps}
        for name in lab.STEP_NAMES:
            self.assertIn(name, names)

    def test_the_sqs_rules_do_not_apply_here(self):
        # No send-message or receive-message, which sqs-retry's rules demand.
        self.assertFalse(any("sqs" in (s.command or "") for s in self.steps))

    def test_every_wait_is_a_known_condition(self):
        waits = {s.wait_for for s in self.steps if s.wait_for}
        self.assertEqual(waits, {"list_error_logged", "list_tasks_allowed"})

    def test_each_rule_catches_its_defect(self):
        base = [Step(name, command="cat x.json") for name in lab.STEP_NAMES
                if name != lab.GRANT]
        grant = 'aws iam put-role-policy --role-name r --policy-name p --policy-document "{}"'
        cases = {
            "no --region": [Step("x", command="aws lambda delete-function --function-name f")],
            "no tag": [Step("x", command='aws lambda create-function --region "$REGION" '
                                         '--function-name f')],
            "no response file": [Step("x", command='aws lambda invoke --region "$REGION" '
                                                   '--function-name f')],
            "wildcard": [Step("y", command=grant.replace("{}", '"Action":"dynamodb:*"'))],
            "two grants": [Step("y", command=grant)],
        }
        refresh = Step("r", command='aws lambda update-function-configuration '
                                    '--region "$REGION" --function-name "$PREFIX-list-tasks"')
        for defect, extra in cases.items():
            with self.subTest(defect):
                steps = base + [Step(lab.GRANT, command=grant), refresh] + extra
                self.assertTrue(lab.validate(steps), defect)
        self.assertEqual(lab.validate(base + [Step(lab.GRANT, command=grant), refresh]), [])

    def test_a_grant_without_replacing_the_instances_is_rejected(self):
        base = [Step(name, command="cat x.json") for name in lab.STEP_NAMES
                if name != lab.GRANT]
        grant = Step(lab.GRANT, command="aws iam put-role-policy --role-name r")
        problems = lab.validate(base + [grant])
        self.assertTrue(any("old credentials" in p for p in problems), problems)


class AGreenRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeAws()
        cls.code, cls.records, cls.readme = go(cls.fake)
        cls.checks = checks_of(cls.records[0])

    def test_passes(self):
        self.assertEqual(self.code, 0, [c for c in self.checks.values() if not c["ok"]])

    def test_scores_each_objective(self):
        for key in EXPECTED["objectives"]:
            self.assertTrue(self.checks[f"objective.{key}"]["ok"], key)

    def test_verifies_the_teardown(self):
        for name in ("teardown.stack_deleted", "teardown.no_leaks",
                     "teardown.all_tagged_resolved"):
            self.assertTrue(self.checks[name]["ok"], name)

    def test_runs_steps_in_a_copy_not_the_repository(self):
        cwds = {c for c, cmd in zip(self.fake.cwds, self.fake.commands)
                if cmd.startswith("python3")}
        self.assertEqual(len(cwds), 1)
        self.assertNotIn(str(ROOT), next(iter(cwds)))

    def test_records_the_lab_and_its_own_version(self):
        record = self.records[0]
        self.assertEqual(record["lab"], "lambda-dynamodb")
        self.assertEqual(record["lab_version"], publish.lab_version(ROOT, "lambda-dynamodb"))
        self.assertNotEqual(record["lab_version"], publish.lab_version(ROOT, "sqs-retry"))

    def test_regenerates_the_lab_readme(self):
        self.assertIn("Pass rate: **100%**", self.readme)

    def test_cleanup_found_nothing_left_after_the_lab_cleaned_up(self):
        self.assertEqual(self.records[0]["measurements"]["cleanup_removed"], 0)


class FailuresNameTheirObjective(unittest.TestCase):
    def failing(self, fake):
        code, records, _ = go(fake)
        self.assertEqual(code, 1)
        return {n for n, c in checks_of(records[0]).items() if not c["ok"]}

    def test_a_wildcard_grant_fails_least_privilege_only(self):
        self.assertEqual(self.failing(FakeAws(grant_wildcard=True)),
                         {"objective.least_privilege_fix"})

    def test_a_write_that_still_overwrites_fails_the_conditional_write(self):
        self.assertEqual(self.failing(FakeAws(safe_write_works=False)),
                         {"objective.conditional_write"})

    def test_an_error_that_never_logs_aborts_and_says_what_was_not_reached(self):
        with mock.patch("harness.shell.time.monotonic", side_effect=range(0, 10**6, 100)):
            failed = self.failing(FakeAws(never_logs=True))
        self.assertIn("run.completed", failed)
        self.assertIn("objective.diagnose_access_denied", failed)
        self.assertNotIn("objective.store_and_read", failed)

    def test_a_failed_provision_still_tears_down(self):
        fake = FakeAws(deploy_ok=False)
        failed = self.failing(fake)
        self.assertIn("run.completed", failed)
        self.assertTrue(any(c.startswith("cdk destroy") for c in fake.commands))

    def test_a_grant_that_never_takes_effect_records_the_reply(self):
        fake = FakeAws()
        fake_put = fake.__call__

        def never_allowed(command, **kw):
            result = fake_put(command, **kw)
            if "put-role-policy" in command or "update-function-configuration" in command:
                fake.policy = fake.pending_policy = None
            return result

        with mock.patch("harness.shell.time.monotonic", side_effect=range(0, 10**6, 100)):
            code, records, _ = go(never_allowed)
        self.assertEqual(code, 1)
        seen = records[0]["measurements"]["diagnostics"]["list_tasks_allowed"]
        self.assertIn("AccessDeniedException", seen["reply"])
        self.assertIn("FunctionError", seen["invoke"])
        diagnosis = records[0]["measurements"]["diagnostics"]["list_tasks_allowed_diagnosis"]
        self.assertEqual(set(diagnosis), {"simulate", "inline_policies", "role", "function"})
        self.assertIn("implicitDeny", diagnosis["simulate"])

    def test_a_leaked_function_fails_the_teardown(self):
        self.assertIn("teardown.no_leaks", self.failing(FakeAws(leak=True)))


class CleanupAfterAnAbort(unittest.TestCase):
    def test_removes_the_policy_before_destroy(self):
        fake = FakeAws()
        fake.policy, fake.functions = "AllowQuery", {"ColdlabLambdaDdb-add-task"}
        env = {"PREFIX": "ColdlabLambdaDdb", "READER_ROLE_NAME": "ColdlabLambdaDdb-reader"}
        removed = lab.cleanup(fake, env, "us-east-2")
        self.assertIsNone(fake.policy)
        self.assertEqual(fake.functions, set())
        self.assertTrue(any("delete-role-policy" in c for c in removed))


class TheSqsLabIsUntouched(unittest.TestCase):
    def test_sqs_retry_defaults_are_unchanged(self):
        with mock.patch.object(runner, "run", side_effect=AssertionError("ran")), \
             mock.patch.object(labrun, "main", side_effect=AssertionError("dispatched")):
            with self.assertRaises(AssertionError) as caught:
                runner.main(["--no-provision"])
        self.assertEqual(str(caught.exception), "ran")

    def test_the_default_readme_links_are_unchanged(self):
        summary = report.summarize([])
        self.assertIn("No runs", report.readme_block(summary))
        block = report.readme_block({"runs": 1, "passed": 1, "pass_rate": 1.0,
                                     "median_seconds": None, "checks": {}})
        self.assertIn("[`health/health.jsonl`](health/health.jsonl)", block)


class Resolvers(unittest.TestCase):
    def test_a_table_resolves_to_describe_table(self):
        self.assertEqual(arns.resolve_command(TABLE_ARN, "us-east-2"),
                         "aws dynamodb describe-table --table-name "
                         "ColdlabLambdaDdb-Tasks-ABC --region us-east-2")

    def test_a_table_sub_resource_is_unresolved(self):
        self.assertIsNone(arns.resolve_command(TABLE_ARN + "/stream/2026", "us-east-2"))


# --- the sandbox, offline ----------------------------------------------------

VALUES = {"partition": "aws", "region": "us-east-2", "account": "111122223333",
          "stack": "ColdlabLambdaDdb", "bucket": "unused", "qualifier": "hnb659fds"}


def role_template():
    class Loader(yaml.SafeLoader):
        pass

    subs = {"AWS::Partition": "aws", "AWS::Region": "us-east-2",
            "AWS::AccountId": "111122223333", "LabStackName": "ColdlabLambdaDdb",
            "CdkQualifier": "hnb659fds"}

    def sub(loader, node):
        text = loader.construct_scalar(node)
        for key, value in subs.items():
            text = text.replace("${" + key + "}", value)
        return text

    Loader.add_constructor("!Sub", sub)
    Loader.add_constructor("!Ref", lambda l, n: subs.get(l.construct_scalar(n), "REF"))
    Loader.add_constructor("!GetAtt", lambda l, n: "GETATT")
    path = ROOT / "bootstrap" / "learner-role-lambda-dynamodb.yaml"
    return yaml.load(path.read_text(), Loader=Loader)


def listed(value):
    return value if isinstance(value, list) else [value]


def matches(statement, action, resource, context):
    actions = listed(statement.get("Action", []))
    if "NotAction" in statement:
        if any(fnmatch.fnmatchcase(action, a) for a in listed(statement["NotAction"])):
            return False
    elif not any(fnmatch.fnmatchcase(action, a) for a in actions):
        return False
    if not any(fnmatch.fnmatchcase(resource, r) for r in listed(statement["Resource"])):
        return False
    for operator, pairs in (statement.get("Condition") or {}).items():
        for key, want in pairs.items():
            have = context.get(key)
            same = have is not None and have in listed(want)
            if operator == "StringEquals" and not same:
                return False
            if operator == "StringNotEquals" and (have is None or same):
                return False
    return True


def decide(statements, action, resource, context):
    """explicitDeny, allowed or implicitDeny, by the policy evaluation rules."""
    if any(s["Effect"] == "Deny" and matches(s, action, resource, context)
           for s in statements):
        return "explicitDeny"
    if any(s["Effect"] == "Allow" and matches(s, action, resource, context)
           for s in statements):
        return "allowed"
    return "implicitDeny"


class TheLearnerRoleCoversTheList(unittest.TestCase):
    """The offline half of the sandbox check, with conditions and denies evaluated."""

    def setUp(self):
        resources = role_template()["Resources"]
        self.boundary = resources["LearnerBoundary"]["Properties"]["PolicyDocument"]["Statement"]
        self.identity = resources["LearnerRole"]["Properties"]["Policies"][0][
            "PolicyDocument"]["Statement"]
        self.reqs = sandbox.requirements("lambda-dynamodb", VALUES)

    def decision(self, req):
        context = {"aws:RequestedRegion": sandbox.region_of(req["resource"], "us-east-2"),
                   **req["context"]}
        both = [decide(p, req["action"], req["resource"], context)
                for p in (self.identity, self.boundary)]
        return "allowed" if both == ["allowed", "allowed"] else "denied"

    def test_every_requirement_holds(self):
        for req in self.reqs:
            with self.subTest(req["why"]):
                self.assertEqual(self.decision(req), req["expected"])

    def test_passing_a_role_needs_the_lambda_context(self):
        req = next(r for r in self.reqs if r["action"] == "iam:PassRole"
                   and r["expected"] == "allowed")
        self.assertEqual(self.decision({**req, "context": {}}), "denied")

    def test_the_boundary_is_attached_and_its_own(self):
        resources = role_template()["Resources"]
        self.assertIn("PermissionsBoundary", resources["LearnerRole"]["Properties"])
        name = resources["LearnerBoundary"]["Properties"]["ManagedPolicyName"]
        self.assertNotEqual(name, "coldlab-learner-boundary")

    def test_the_check_targets_the_named_role(self):
        calls = []

        def fake(args):
            calls.append(args)
            if args[:2] == ["sts", "get-caller-identity"]:
                return {"Account": "111122223333",
                        "Arn": "arn:aws:iam::111122223333:user/instructor"}
            if args[:2] == ["iam", "list-attached-role-policies"]:
                return {"AttachedPolicies": []}
            return {"EvaluationResults": [{"EvalDecision": "implicitDeny"}]}

        sandbox.main(["--lab", "lambda-dynamodb", "--role", "coldlab-learner-ddb",
                      "--stack", "ColdlabLambdaDdb"], run=fake)
        sources = {c[c.index("--policy-source-arn") + 1] for c in calls
                   if "--policy-source-arn" in c}
        self.assertEqual(sources, {"arn:aws:iam::111122223333:role/coldlab-learner-ddb"})
        passrole = [c for c in calls if "iam:PassRole" in c]
        self.assertTrue(all(any("iam:PassedToService" in a for a in c) for c in passrole))


class TheStack(unittest.TestCase):
    """Synthesizes the stack when the CDK library is installed, as it is in CI."""

    @classmethod
    def setUpClass(cls):
        try:
            import aws_cdk  # noqa: F401
        except Exception:  # not installed, or jsii cannot start here
            raise unittest.SkipTest("aws-cdk-lib is not importable here")
        import os
        import subprocess
        import sys
        out = tempfile.mkdtemp()
        subprocess.run([sys.executable, "app.py"], check=True, timeout=300,
                       cwd=ROOT / "lab" / "lambda-dynamodb" / "infra",
                       env={**os.environ, "CDK_OUTDIR": out,
                            "CDK_DEFAULT_ACCOUNT": "111122223333",
                            "JSII_RUNTIME_PACKAGE_CACHE": "disabled"})
        cls.resources = json.loads(
            (Path(out) / "ColdlabLambdaDdb.template.json").read_text())["Resources"]

    def of(self, kind):
        return {k: v for k, v in self.resources.items() if v["Type"] == kind}

    def test_the_reader_may_get_but_not_query(self):
        policies = self.of("AWS::IAM::Policy")
        reader = next(v for k, v in policies.items() if k.startswith("ReaderRole"))
        actions = {a for s in reader["Properties"]["PolicyDocument"]["Statement"]
                   for a in listed(s["Action"])}
        self.assertIn("dynamodb:GetItem", actions)
        self.assertNotIn("dynamodb:Query", actions)

    def test_both_roles_are_named_and_bounded(self):
        names = {v["Properties"]["RoleName"] for v in self.of("AWS::IAM::Role").values()
                 if "PermissionsBoundary" in v["Properties"]}
        self.assertEqual(names, {"ColdlabLambdaDdb-writer", "ColdlabLambdaDdb-reader"})

    def test_the_table_is_destroyed_with_the_stack(self):
        table = next(iter(self.of("AWS::DynamoDB::Table").values()))
        self.assertEqual(table["DeletionPolicy"], "Delete")


if __name__ == "__main__":
    unittest.main()
