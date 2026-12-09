"""The provision, run, check and teardown loop for labs registered in `harness/labs`.

    python -m harness.run --lab lambda-dynamodb

`run.py` hands any lab other than sqs-retry to `main` here. The loop is the
same one `run.py` runs for sqs-retry, with the lab-specific parts moved into a
module: provision with `cdk deploy` from `lab/<lab>/infra`, run the lab
document's own commands, check each objective, and tear down in a `finally`
block, then verify the teardown by querying rather than by trusting the
destroy command's exit code.

Two differences from sqs-retry, both because this kind of lab has the learner
create resources. The steps run in a temporary copy of the lab's starter
files, so a run never edits the repository. And the lab module's `cleanup`
deletes the learner-created resources before `cdk destroy`, whether or not the
lab's own cleanup steps were reached.

A lab module provides: LAB, STACK, OUTPUTS, WORKFILES, env(outputs, region),
conditions(run, env, region, workdir), observe_after(run, env, region, step),
checks(expected, obs), validate(steps) and cleanup(run, env, region).
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path

import yaml

from harness import arns, checks, labs, parse, publish, report
from harness.shell import Timeout, poll_until, run
from harness.steps import lab_steps

ROOT = Path(__file__).resolve().parents[1]


def utc_now() -> str:
    import datetime as dt

    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def health_dir(lab: str) -> Path:
    """Each lab keeps its own record, so one lab's runs never count for another."""
    return ROOT / "health" / lab


def readme(lab: str) -> Path:
    return ROOT / "lab" / lab / "README.md"


def stack_outputs(stack: str, region: str) -> dict:
    result = run(f"aws cloudformation describe-stacks --stack-name {stack} "
                 f"--region {region}", check=True)
    return parse.stack_outputs(result.json())


def stack_exists(stack: str, region: str) -> bool:
    return run(f"aws cloudformation describe-stacks --stack-name {stack} "
               f"--region {region}").ok


def resolve_tagged(region: str, tag_key: str, lab: str) -> list[dict]:
    """Tagged ARNs for this lab only, each resolved against its own service.

    Filtered on coldlab:lab as well as the managed tag, so another lab's
    leftovers cannot fail this lab's teardown check, or hide behind it.
    """
    result = run(f"aws resourcegroupstaggingapi get-resources --region {region} "
                 f"--tag-filters Key={tag_key},Values=true Key=coldlab:lab,Values={lab}",
                 check=True)
    resolved = []
    for arn in parse.tagged_arns(result.json()):
        command = arns.resolve_command(arn, region)
        if command is None:
            resolved.append({"arn": arn, "status": "unresolved", "via": None})
            continue
        resolved.append({"arn": arn, "status": "leak" if run(command).ok else "gone",
                         "via": command})
    return resolved


def execute(module, steps, env, region, workdir, log, obs: dict) -> None:
    """Run every step, filling `obs` as it goes so an abort keeps what it had."""
    stdout, observed = obs.setdefault("stdout", {}), obs.setdefault("observed", {})
    waits = obs.setdefault("waits", {})
    notes = obs.setdefault("diagnostics", {})
    conditions = module.conditions(run, env, region, workdir, notes)

    for step in steps:
        if step.wait_for:
            log(f"  waiting: {step.name}")
            try:
                poll = poll_until(conditions[step.wait_for], timeout=step.timeout,
                                  interval=10, description=step.wait_for)
            except Timeout:
                log(f"    last seen: {notes.get(step.wait_for)}")
                if hasattr(module, "diagnose"):
                    found = module.diagnose(run, env, region, step.wait_for)
                    if found:
                        notes[f"{step.wait_for}_diagnosis"] = found
                        for name, value in found.items():
                            log(f"    {name}: {value}")
                raise
            waits[step.wait_for] = round(poll.seconds, 1)
            waits[f"{step.wait_for}_polls"] = poll.attempts
            log(f"    true after {poll.seconds:.0f}s ({poll.attempts} polls)")
            continue

        log(f"  step: {step.name}")
        result = run(step.command, cwd=workdir, env=env)
        if result.returncode not in step.expect_exit:
            raise RuntimeError(
                f"step {step.name!r} exited {result.returncode}, "
                f"expected one of {list(step.expect_exit)}: {step.command}\n"
                f"{(result.stderr or result.stdout).strip()}")
        stdout[step.name] = result.stdout
        extra = module.observe_after(run, env, region, step.name)
        if extra:
            observed[step.name] = extra


def main(args) -> int:
    module = labs.get(args.lab)
    if module is None:
        raise SystemExit(f"no lab module registered for {args.lab!r}; see harness/labs")

    stack = args.stack or module.STACK
    lab_dir = ROOT / "lab" / args.lab
    infra = str(lab_dir / "infra")
    expected = yaml.safe_load((lab_dir / "expected.yaml").read_text(encoding="utf-8"))
    health = Path(args.health_dir) if args.health_dir else health_dir(args.lab)
    readme_path = args.readme or str(readme(args.lab))

    started_at, started = utc_now(), time.monotonic()
    run_id = started_at.replace(":", "").replace("-", "")

    def log(message):
        print(message, flush=True)

    log(f"coldlab run {run_id}  lab={args.lab} region={args.region}")
    cdk_env = {"COLDLAB_REGION": args.region, "AWS_REGION": args.region,
               "AWS_DEFAULT_REGION": args.region}
    all_checks: list[checks.Check] = []
    obs: dict = {}
    error = None
    # Enough to clean up by name even if the stack outputs were never read.
    env = {"PREFIX": stack, "READER_ROLE_NAME": f"{stack}-reader"}
    workdir = tempfile.mkdtemp(prefix=f"coldlab-{args.lab}-")

    try:
        for name in module.WORKFILES:
            shutil.copy(lab_dir / name, workdir)

        if not args.no_provision:
            log(f"  provisioning (cdk deploy) into {args.region}")
            run("cdk deploy --require-approval never", cwd=infra,
                env=cdk_env, timeout=1800, check=True)

        outputs = stack_outputs(stack, args.region)
        missing = set(module.OUTPUTS) - set(outputs)
        if missing:
            raise RuntimeError(f"stack outputs missing: {sorted(missing)}")
        env = module.env(outputs, args.region)
        env["PREFIX"] = stack

        execute(module, lab_steps(args.region, lab=args.lab), env, args.region,
                workdir, log, obs)

    except (Timeout, RuntimeError, KeyError, OSError) as exc:
        error = f"{type(exc).__name__}: {exc}"
        log(f"  ERROR {error}")

    finally:
        if args.keep:
            log("  teardown SKIPPED (--keep). Resources are still running.")
        else:
            removed = module.cleanup(run, env, args.region)
            obs["cleanup_removed"] = len(removed)
            log(f"  cleanup: removed {len(removed)} learner-created resource(s) "
                "the lab's own steps had not")
            log("  tearing down (cdk destroy)")
            destroy = run("cdk destroy --force", cwd=infra, env=cdk_env, timeout=1800)
            if not destroy.ok:
                log(f"    cdk destroy exited {destroy.returncode}; verifying anyway")
            teardown_obs = {"stack_exists": stack_exists(stack, args.region),
                            "tagged": resolve_tagged(args.region, args.tag_key, args.lab)}
            obs["teardown"] = teardown_obs
        shutil.rmtree(workdir, ignore_errors=True)

    # Scored even after an abort, so the record says which objectives were
    # reached rather than only that the run stopped.
    all_checks += module.checks(expected, obs)
    if "teardown" in obs:
        all_checks += checks.teardown(expected, obs["teardown"])
    all_checks.insert(0, checks.Check(
        "run.completed", error is None, "every step ran", error or "yes",
        note="Set when the run aborted. Objectives after the abort fail as "
             "'not reached', which is a fact about this run, not about the lab."))

    passed, failures = checks.verdict(all_checks)
    log("")
    for check in all_checks:
        log("  " + check.line())

    seconds = time.monotonic() - started
    record = {
        "run_id": run_id, "started_at": started_at, "seconds": round(seconds, 1),
        "passed": passed, "lab": args.lab,
        "lab_version": publish.lab_version(ROOT, args.lab),
        "region": args.region, "ci": bool(os.environ.get("GITHUB_ACTIONS")),
        "error": error,
        "measurements": {"waits": obs.get("waits", {}),
                         "observed": obs.get("observed", {}),
                         "cleanup_removed": obs.get("cleanup_removed"),
                         # What each polled condition last saw, so a timeout
                         # carries its cause into the record.
                         "diagnostics": obs.get("diagnostics", {}),
                         "steps_reached": len(obs.get("stdout", {}))},
        "checks": [{"name": c.name, "ok": c.ok, "gating": c.gating,
                    "expected": str(c.expected), "actual": str(c.actual)}
                   for c in all_checks],
    }
    health.mkdir(parents=True, exist_ok=True)
    report.append_record(health / "health.jsonl", record)
    links = (os.path.relpath(health / "health.jsonl", Path(readme_path).parent),
             os.path.relpath(health / "HEALTH.md", Path(readme_path).parent))
    summary = report.regenerate(health / "health.jsonl", health / "HEALTH.md",
                                readme_path, links=links)

    log("")
    log(f"  {'PASS' if passed else 'FAIL'} in {seconds:.0f}s  "
        f"({len(failures)} failing check(s), "
        f"{sum(1 for c in failures if c.gating)} gating)")
    log(f"  health: {summary['runs']} runs, {summary['pass_rate'] * 100:.0f}% pass rate")
    return 0 if passed else 1
