#!/usr/bin/env python3
"""CDK entry point for the Lambda and DynamoDB lab.

The same rules as the SQS lab's app in infra/app.py: the account comes from the
environment, and the region from COLDLAB_REGION, never from CDK_DEFAULT_REGION,
which the CDK CLI always sets from the credentials and so can never fall back.
"""

import os

import aws_cdk as cdk

from lab_stack import LabStack

REGION = os.environ.get("COLDLAB_REGION", "us-east-2")

app = cdk.App()
LabStack(
    app,
    "ColdlabLambdaDdb",
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=REGION,
    ),
    description="The Lambda and DynamoDB lab environment, provisioned and torn down per run.",
)
app.synth()
