# Lab: Lambda functions that read and write DynamoDB

**Time:** about sixty minutes, including reading. The commands themselves take
under ten.
**Cost:** a few cents at most, provided you run the cleanup at the end.

## Objectives

After this lab you can:

1. Store and read items in a DynamoDB table by partition key and sort key.
2. Deploy a Lambda function that writes to the table, and invoke it.
3. Diagnose a function that fails with `AccessDeniedException`, from its
   response and its log.
4. Fix that failure by granting one action on one table, and no more.
5. Stop a duplicate request from silently overwriting data, with a conditional
   write.

Each objective is checked separately by the harness that runs this lab every
time it changes, so a failure says which one broke.

## The environment

The stack gives you a table and two roles. You build the functions.

- A table keyed by `userId` (partition key) and `taskId` (sort key), with
  on-demand capacity and no data in it.
- A **writer** role that may `PutItem` on that table and write its own logs.
- A **reader** role that may `GetItem` on that table and write its own logs.
  It may not `Query`. That is deliberate, and task 4 is about it.

Both roles carry a permissions boundary that caps them at this one table and
their own log groups. Whatever policy you attach in task 5, a function using
these roles cannot reach anything else in the account.

## Before you start

You need the `aws` and `cdk` CLIs, Python 3, credentials for an account you
may create resources in, and the stack deployed from this lab's folder:

```bash
# not run by the harness: the harness provisions the stack itself
cd infra
cdk deploy
cd ..
```

Run every command after this one from `lab/lambda-dynamodb`, the folder holding
`add_task.py`. The commands read and write files there.

## Set up your shell

```bash
# not run by the harness: the harness reads the stack outputs itself
export REGION=us-east-2
export PREFIX=ColdlabLambdaDdb
out() { aws cloudformation describe-stacks --stack-name "$PREFIX" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
export TABLE=$(out TableName) TABLE_ARN=$(out TableArn)
export WRITER_ROLE=$(out WriterRoleArn) READER_ROLE=$(out ReaderRoleArn)
export READER_ROLE_NAME=$(out ReaderRoleName)
echo "$TABLE"; echo "$TABLE_ARN"; echo "$WRITER_ROLE"; echo "$READER_ROLE"; echo "$READER_ROLE_NAME"
```

Five non-empty lines before going on. They live only in this terminal window.

## Task 1: Store two items and read them back

A table item is a set of attributes, and every item has the key attributes.
Here the key is the pair: a user, and one of that user's tasks.

```bash
# step: put the first task
aws dynamodb put-item --region "$REGION" --table-name "$TABLE" --item '{"userId":{"S":"u1"},"taskId":{"S":"t1"},"title":{"S":"Buy milk"}}'
```

```bash
# step: put the second task
aws dynamodb put-item --region "$REGION" --table-name "$TABLE" --item '{"userId":{"S":"u1"},"taskId":{"S":"t2"},"title":{"S":"Book the car service"}}'
```

Both print nothing. A `PutItem` that succeeds returns an empty response unless
you ask for the old values back.

```bash
# step: count the user's tasks
aws dynamodb query --region "$REGION" --table-name "$TABLE" --key-condition-expression "userId = :u" --expression-attribute-values '{":u":{"S":"u1"}}' --select COUNT
```

`"Count": 2`. A query reads every item under one partition key, which is why
the key design decides which questions are cheap to ask. "All tasks for one
user" is one query here. "All tasks titled Buy milk" would be a scan of the
whole table.

## Task 2: Deploy a function that writes

Lambda runs a zip of your code. Python's standard library can make one, so
this works the same on macOS, Linux and Windows:

```bash
# step: zip the add-task function
python3 -m zipfile -c add_task.zip add_task.py
```

```bash
# step: create the add-task function
aws lambda create-function --region "$REGION" --function-name "$PREFIX-add-task" --runtime python3.13 --handler add_task.handler --role "$WRITER_ROLE" --zip-file fileb://add_task.zip --environment "Variables={TABLE_NAME=$TABLE}" --tags '{"coldlab:managed":"true","coldlab:lab":"lambda-dynamodb"}'
```

The table's name reaches the code as an environment variable, so the same zip
works against any table. `TABLE_NAME` rather than something like `AWS_REGION`:
Lambda reserves some names and refuses to let you set them.

A new function is `Pending` for a few seconds before it can run. Wait for it
rather than guessing:

```bash
# step: wait for the add-task function to be active
aws lambda wait function-active-v2 --region "$REGION" --function-name "$PREFIX-add-task"
```

```bash
# step: add a task through the function
aws lambda invoke --region "$REGION" --function-name "$PREFIX-add-task" --cli-binary-format raw-in-base64-out --payload '{"userId":"u1","taskId":"t3","title":"Call the vet"}' add.json
```

The command prints `"StatusCode": 200` and no `FunctionError`. What the
function returned is in the file:

```bash
# step: read what add-task returned
cat add.json
```

`{"status": "created", "taskId": "t3"}`.

## Task 3: Deploy a function that reads

```bash
# step: zip the list-tasks function
python3 -m zipfile -c list_tasks.zip list_tasks.py
```

```bash
# step: create the list-tasks function
aws lambda create-function --region "$REGION" --function-name "$PREFIX-list-tasks" --runtime python3.13 --handler list_tasks.handler --role "$READER_ROLE" --zip-file fileb://list_tasks.zip --environment "Variables={TABLE_NAME=$TABLE}" --tags '{"coldlab:managed":"true","coldlab:lab":"lambda-dynamodb"}'
```

```bash
# step: wait for the list-tasks function to be active
aws lambda wait function-active-v2 --region "$REGION" --function-name "$PREFIX-list-tasks"
```

```bash
# step: list tasks before the fix
aws lambda invoke --region "$REGION" --function-name "$PREFIX-list-tasks" --cli-binary-format raw-in-base64-out --payload '{"userId":"u1"}' list.json
```

Look at the output before the file. `"StatusCode": 200` and
`"FunctionError": "Unhandled"`. The status code says Lambda ran the function;
`FunctionError` says the function itself failed. A script that checks only the
exit code, or only the status code, will report this as a success.

## Task 4: Find out why

```bash
# step: read what list-tasks returned
cat list.json
```

The error message names the action that was refused, `dynamodb:Query`, and
the role that tried it. That is most of a diagnosis already.

The function's log says the same, and the log is where you look when you did
not invoke the function yourself. Log delivery takes a little while after an
invocation:

```bash
# step: wait for the error to reach the log
# harness waits for: list_error_logged (timeout 180s)
sleep 30
```

```bash
# step: find the error in the log
aws logs filter-log-events --region "$REGION" --log-group-name "/aws/lambda/$PREFIX-list-tasks" --filter-pattern AccessDeniedException --query "length(events)"
```

A number above zero. If you get `ResourceNotFoundException`, the log group
does not exist yet: wait and run it again.

Why `GetItem` was not enough: `GetItem` reads one item when you know its whole
key. This function asks for every task of one user without knowing the task
IDs, which is a `Query`, and the two are separate permissions.

## Task 5: Grant one action on one table

The tempting fix is `dynamodb:*` on `*`. It works, and it lets this function
delete every table in the account. The fix the error asks for is narrower:
`Query`, on this table.

```bash
# step: allow the reader role to query the table
aws iam put-role-policy --role-name "$READER_ROLE_NAME" --policy-name AllowQuery --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"dynamodb:Query\",\"Resource\":\"$TABLE_ARN\"}]}"
```

The policy is in place, and the function will still be refused. A running
function keeps the credentials it started with, so the instance that already
failed carries on failing with the old permissions. AWS's guidance is to make
a trivial change to the function's code or configuration after adding a
permission, which replaces the running instances. A new description is the
smallest such change:

```bash
# step: replace the running list-tasks instances
aws lambda update-function-configuration --region "$REGION" --function-name "$PREFIX-list-tasks" --description "Query allowed"
```

```bash
# step: wait for the list-tasks update to finish
aws lambda wait function-updated-v2 --region "$REGION" --function-name "$PREFIX-list-tasks"
```

Then expect to wait, longer than feels reasonable. On the first run of this
lab that passed, the function was still refused for about five minutes after
the policy was attached and the instances replaced, and then it worked. The
earlier runs gave up after three minutes and looked exactly like a wrong
policy: the error still says no identity-based policy allows the action,
while the policy that allows it is right there. IAM documents that its
changes take time to reach everywhere they are checked, and that is the
likeliest cause; one passing run does not say how long the wait usually is.
Every run's figure goes into the health record, so this paragraph will not
repeat one. It is the most useful thing in this task to have seen once.

So check the policy you wrote (`aws iam get-role-policy --role-name
"$READER_ROLE_NAME" --policy-name AllowQuery`), and if it is right, wait and
try again rather than widening it:

```bash
# step: wait for the new permission to take effect
# harness waits for: list_tasks_allowed (timeout 600s)
sleep 300
```

If the next step still shows `FunctionError`, wait a minute and run it again.

```bash
# step: list tasks after the fix
aws lambda invoke --region "$REGION" --function-name "$PREFIX-list-tasks" --cli-binary-format raw-in-base64-out --payload '{"userId":"u1"}' list.json
```

No `FunctionError` this time.

```bash
# step: read the task list
cat list.json
```

`{"count": 3, "taskIds": ["t1", "t2", "t3"]}`: two from the command line, one
from the function.

## Task 6: Stop a retry from overwriting a task

Send the same task again, the way a client does when it times out and retries:

```bash
# step: add the same task again with the starter code
aws lambda invoke --region "$REGION" --function-name "$PREFIX-add-task" --cli-binary-format raw-in-base64-out --payload '{"userId":"u1","taskId":"t3","title":"Call the vet about the cat"}' add.json
```

```bash
# step: read the result of the repeated add
cat add.json
```

`"created"` again. The first title is gone, replaced without a word. With a
title that is a nuisance; with a balance or an order it is lost data.

A conditional write fixes this inside the database, where it cannot race:
DynamoDB refuses the write if an item with this key already exists.

```bash
# step: change add-task to use a conditional write
python3 apply_safe_write.py
```

Read the diff it prints. Two things changed: the write carries
`ConditionExpression="attribute_not_exists(taskId)"`, and the function catches
`ConditionalCheckFailedException` and reports a duplicate. Any other error
still fails the function, on purpose.

```bash
# step: zip the changed add-task function
python3 -m zipfile -c add_task.zip add_task.py
```

```bash
# step: deploy the changed add-task function
aws lambda update-function-code --region "$REGION" --function-name "$PREFIX-add-task" --zip-file fileb://add_task.zip
```

```bash
# step: wait for the update to finish
aws lambda wait function-updated-v2 --region "$REGION" --function-name "$PREFIX-add-task"
```

```bash
# step: add the same task with the safe write
aws lambda invoke --region "$REGION" --function-name "$PREFIX-add-task" --cli-binary-format raw-in-base64-out --payload '{"userId":"u1","taskId":"t3","title":"Call the vet again"}' add.json
```

```bash
# step: read the duplicate result
cat add.json
```

`{"status": "duplicate", "taskId": "t3"}`, and the stored title is unchanged.
A new task still goes in:

```bash
# step: add a new task with the safe write
aws lambda invoke --region "$REGION" --function-name "$PREFIX-add-task" --cli-binary-format raw-in-base64-out --payload '{"userId":"u1","taskId":"t4","title":"Renew the passport"}' add.json
```

```bash
# step: read the new task result
cat add.json
```

`{"status": "created", "taskId": "t4"}`.

## Clean up

The functions, the policy you added and the log groups are yours, not the
stack's, so `cdk destroy` does not know about them. Delete them first:

```bash
# step: delete the add-task function
aws lambda delete-function --region "$REGION" --function-name "$PREFIX-add-task"
```

```bash
# step: delete the list-tasks function
aws lambda delete-function --region "$REGION" --function-name "$PREFIX-list-tasks"
```

```bash
# step: remove the query policy
aws iam delete-role-policy --role-name "$READER_ROLE_NAME" --policy-name AllowQuery
```

```bash
# step: delete the add-task log group
aws logs delete-log-group --region "$REGION" --log-group-name "/aws/lambda/$PREFIX-add-task"
```

```bash
# step: delete the list-tasks log group
aws logs delete-log-group --region "$REGION" --log-group-name "/aws/lambda/$PREFIX-list-tasks"
```

Then the stack, which deletes the table and its data with it:

```bash
# not run by the harness: the harness tears down the stack and then verifies it
cd infra
cdk destroy
```

If `cdk destroy` fails on the reader role, the `AllowQuery` policy is still
attached: run the policy step above and try again.

## What you did not write

No retry loop for the duplicate, no read-before-write to check whether the
task exists, and no lock. The read-then-write version has a gap between the
read and the write where a second request can slip in; the condition is
evaluated by DynamoDB as part of the write itself, so there is no gap.
