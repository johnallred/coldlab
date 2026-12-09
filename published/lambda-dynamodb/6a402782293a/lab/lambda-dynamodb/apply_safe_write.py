"""Make add_task.py refuse to overwrite an existing task, and show the change.

    python3 apply_safe_write.py

Prints the diff it applies, so the change is read rather than pasted. Running
it twice is safe: the second run finds the change already made and says so.

The change: a condition on the write, `attribute_not_exists(taskId)`, which
DynamoDB evaluates against the item already stored under the same key. If
one exists the write is refused with ConditionalCheckFailedException, and the
function reports a duplicate instead of silently replacing the task.
"""

import difflib
import sys
from pathlib import Path

PATH = Path(__file__).with_name("add_task.py")

OLD_IMPORT = "import boto3\n"
NEW_IMPORT = "import boto3\nfrom botocore.exceptions import ClientError\n"

OLD_WRITE = """    TABLE.put_item(Item=item)
    print(json.dumps({"added": item}))
"""
NEW_WRITE = """    try:
        TABLE.put_item(Item=item,
                       ConditionExpression="attribute_not_exists(taskId)")
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        print(json.dumps({"duplicate": item["taskId"]}))
        return {"status": "duplicate", "taskId": item["taskId"]}
    print(json.dumps({"added": item}))
"""


def main() -> int:
    before = PATH.read_text(encoding="utf-8")
    if "attribute_not_exists" in before:
        print("add_task.py already has the conditional write; nothing to do.")
        return 0
    if OLD_WRITE not in before or OLD_IMPORT not in before:
        print("add_task.py does not match the starter code, so this script "
              "will not guess. Make the change by hand from the diff in the "
              "lab document.", file=sys.stderr)
        return 1
    after = before.replace(OLD_IMPORT, NEW_IMPORT, 1).replace(OLD_WRITE, NEW_WRITE, 1)
    sys.stdout.writelines(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        "add_task.py (before)", "add_task.py (after)"))
    PATH.write_text(after, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
