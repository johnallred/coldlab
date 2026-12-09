"""List one user's tasks.

Queries by partition key, which needs dynamodb:Query on the table. The role
this function starts with has dynamodb:GetItem only, so the first invocation
fails with AccessDeniedException. That failure is the point of task 4.

The error is not caught. An uncaught error is what makes Lambda report a
FunctionError and write the message to the function's log, which is where the
lab sends you to look.
"""

import json
import os

import boto3
from boto3.dynamodb.conditions import Key

TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def handler(event, context):
    response = TABLE.query(KeyConditionExpression=Key("userId").eq(event["userId"]))
    items = response["Items"]
    print(json.dumps({"userId": event["userId"], "count": len(items)}))
    return {"count": len(items), "taskIds": sorted(i["taskId"] for i in items)}
