"""The Lambda and DynamoDB lab, as infrastructure.

What the learner does not build: a table, two execution roles and the boundary
that caps them. What the learner does build, from the lab document: the two
functions. Everything here is tagged so teardown can be verified by querying,
and everything is destroyed with the stack.

The reader role can GetItem but not Query, on purpose. The lab's list function
queries, so its first run fails with AccessDeniedException, and the learner
fixes it with one action on one table. That is the lab's lesson in least
privilege, and it is why the learner may edit this one role's inline policy.

Letting a learner write an IAM policy is the risky part, so both roles carry a
permissions boundary. Whatever the learner writes, a function using these roles
can reach only this table and its own log groups.
"""

from aws_cdk import CfnOutput, RemovalPolicy, Stack, Tags
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from constructs import Construct

LAB = "lambda-dynamodb"


class LabStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)
        prefix = construct_id

        # On-demand capacity: a sixty-minute lab has no capacity to plan, and an
        # idle table costs nothing. No seed data, so every run starts empty.
        table = dynamodb.Table(
            self,
            "Tasks",
            partition_key=dynamodb.Attribute(name="userId", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="taskId", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        log_groups = f"arn:{self.partition}:logs:{self.region}:{self.account}:log-group:/aws/lambda/{prefix}-*"

        # The most either function can ever do, whatever its own policy says.
        boundary = iam.ManagedPolicy(
            self,
            "FunctionBoundary",
            managed_policy_name=f"{prefix}-function-boundary",
            description="Caps the lab's function roles at this table and their own logs.",
            statements=[
                iam.PolicyStatement(
                    actions=["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query",
                             "dynamodb:UpdateItem", "dynamodb:DeleteItem"],
                    resources=[table.table_arn],
                ),
                iam.PolicyStatement(
                    actions=["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
                    resources=[log_groups, f"{log_groups}:*"],
                ),
            ],
        )

        def function_role(name: str, actions: list[str]) -> iam.Role:
            role = iam.Role(
                self,
                f"{name.capitalize()}Role",
                role_name=f"{prefix}-{name}",
                assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
                permissions_boundary=boundary,
                description=f"The lab's {name} function role.",
            )
            role.add_to_policy(iam.PolicyStatement(actions=actions, resources=[table.table_arn]))
            role.add_to_policy(iam.PolicyStatement(
                actions=["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
                resources=[log_groups, f"{log_groups}:*"],
            ))
            return role

        writer = function_role("writer", ["dynamodb:PutItem"])
        # GetItem but not Query: the deliberate failure in the lab's task 4.
        reader = function_role("reader", ["dynamodb:GetItem"])

        Tags.of(self).add("coldlab:lab", LAB)
        Tags.of(self).add("coldlab:managed", "true")

        CfnOutput(self, "TableName", value=table.table_name)
        CfnOutput(self, "TableArn", value=table.table_arn)
        CfnOutput(self, "WriterRoleArn", value=writer.role_arn)
        CfnOutput(self, "ReaderRoleArn", value=reader.role_arn)
        CfnOutput(self, "ReaderRoleName", value=reader.role_name)
