"""Add one task for one user.

The starter version. It writes with a plain PutItem, so adding the same task
twice overwrites the first one without saying so. Task 6 of the lab changes
that, with `python3 apply_safe_write.py`.
"""

import json
import os

import boto3

TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def handler(event, context):
    item = {"userId": event["userId"], "taskId": event["taskId"],
            "title": event.get("title", "")}
    TABLE.put_item(Item=item)
    print(json.dumps({"added": item}))
    return {"status": "created", "taskId": item["taskId"]}
