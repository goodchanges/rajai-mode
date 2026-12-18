# Rajai Mode infrastructure

Run these commands in PowerShell from the repository root with AWS CLI credentials for the intended account. The stack uses `ap-southeast-2` and creates named IAM roles. EC2 instances and CloudFront are reserved for day 2.

## Validate and deploy

```powershell
aws cloudformation validate-template --template-body file://infra/template.yaml --region ap-southeast-2
if ($LASTEXITCODE -ne 0) { throw "Template validation failed." }
aws cloudformation deploy --template-file infra/template.yaml --stack-name rajai-mode --capabilities CAPABILITY_NAMED_IAM --region ap-southeast-2
```

The default S3 CORS origin is `http://localhost:3000`. To allow another origin, append `--parameter-overrides "WebOrigins=http://localhost:3000,https://app.example.com"` to the deploy command, replacing the example origin.

The server role covers the Bedrock inference profiles and their destination models. A successful deploy does not test model access. [AWS requires every destination region to be allowed by the organization's policies](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html). The APAC profiles can route outside Sydney.

## Print API settings

After deployment succeeds, use the backend virtual environment.

```powershell
.\api\.venv\Scripts\python.exe .\infra\outputs_to_env.py rajai-mode
```

The stack name defaults to `rajai-mode`. The script prints eight lines for `api/.env` and leaves files unchanged. Set `STORE=dynamo` in `api/.env` to use the tables. Keep the scheduler poller disabled on laptops.

## Diagnose a failed deployment

Stop on missing credentials, an explicit deny or a service control policy error. For a policy denial, record the blocked resource and action and do not retry. For other failures, inspect the events.

```powershell
aws cloudformation describe-stack-events --stack-name rajai-mode --max-items 20 --region ap-southeast-2
```

If the stack is in `ROLLBACK_COMPLETE` after a failed creation, delete it and wait for deletion before retrying a corrected template. Do not retry a policy denial.

## Delete the stack

Deletion removes the tables and queued messages. Point-in-time recovery is off. Back up anything you need first. CloudFormation can delete the bucket only when it is empty. Check the generated bucket name and its contents before removing any objects.

```powershell
$bucket = aws cloudformation describe-stacks --stack-name rajai-mode --region ap-southeast-2 --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue | [0]" --output text
if ($LASTEXITCODE -ne 0) { throw "Could not read the stack." }
if ($bucket -and $bucket -ne "None") { aws s3 ls "s3://$bucket/" --recursive --region ap-southeast-2 }
```

If the listing contains objects and you intend to delete all of them, run `aws s3 rm "s3://$bucket/" --recursive --region ap-southeast-2` in the same session. Skip this step for an empty bucket or a rolled-back creation with no outputs.

```powershell
aws cloudformation delete-stack --stack-name rajai-mode --region ap-southeast-2
if ($LASTEXITCODE -ne 0) { throw "Stack deletion request failed." }
aws cloudformation wait stack-delete-complete --stack-name rajai-mode --region ap-southeast-2
```
