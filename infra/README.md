# Rajai Mode infrastructure

Run these commands in PowerShell from the repository root with AWS CLI credentials for the intended account. The stack uses `ap-southeast-2` and creates named IAM roles. New stacks default to day-1 resources only. For an existing stack, use the server deployment script below.

## Create a day-1 stack

```powershell
aws cloudformation validate-template --template-body file://infra/template.yaml --region ap-southeast-2
if ($LASTEXITCODE -ne 0) { throw "Template validation failed." }
aws cloudformation deploy --template-file infra/template.yaml --stack-name rajai-mode --capabilities CAPABILITY_NAMED_IAM --region ap-southeast-2
```

The default S3 CORS origin is `http://localhost:3000`. To allow another origin, append `--parameter-overrides "WebOrigins=http://localhost:3000,https://app.example.com"` to the deploy command, replacing the example origin.

The server role covers the Bedrock inference profiles and their destination models. A successful deploy does not test model access. [AWS requires every destination region to be allowed by the organization's policies](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html). The APAC profiles can route outside Sydney.

## Deploy the server and HTTPS endpoints

With the existing `rajai-mode` stack and AWS CLI v2 credentials, run from the repository root in PowerShell 7.

```powershell
aws cloudformation validate-template --template-body file://infra/template.yaml --region ap-southeast-2
if ($LASTEXITCODE -ne 0) { throw "Template validation failed." }
.\infra\deploy-server.ps1
```

Use the script for server updates too. It reads the live stack, passes every parameter explicitly to both deployments, and inspects each change set before execution. It rejects changes outside the server resources, removals and replacements. The script checks the running AMI against SSM when the dynamic image reference is the only conditional change. Changing the security group list on an existing instance caused CloudFormation to replace it and delete its root volume. The script rejects that change. A fresh stack creates the instance with both groups already attached. The deployed day-1 `ServerRole` still has legacy Transcribe permissions removed from Git. The script preserves the stack's role definition in a temporary deployment copy and removes that copy on exit. It does not use Transcribe. A direct deployment of the repository template could change that role.

1. The first update keeps `WebOrigins` and any existing origin and instance type. It sets `DeployServer=true` and looks up the Sydney CloudFront origin-facing prefix list. New servers use `m7i-flex.large` (2 vCPU, 8 GiB) on the AWS Free plan. Run one bot at a time with `base.en` and int8 for live transcription. The server uses a default public subnet, Ubuntu 24.04 amd64, a 60 GB gp3 root volume and the existing instance profile. IMDSv2 is required with hop limit 2. On first boot, user data creates a private 4 GiB `/swapfile`, enables swap and adds it to `/etc/fstab` for subsequent boots. Check with `swapon --show` after cloud-init completes.
2. The script checks the instance public DNS name against the assigned Elastic IP. A nonempty `ApiOriginDomain` enables both distributions. If needed, the second update sets the verified hostname and keeps the other parameters.

The script prints `InstanceId`, `ElasticIp`, `ApiUrl` and `WebUrl`. Both CloudFront distributions redirect viewers to HTTPS and forward all seven methods without caching. Separate security groups restrict ports 8000 (API) and 3000 (web) to the shared CloudFront origin-facing prefix list. Keep API authentication enabled. Follow the [web hosting guide](../docs/web-hosting.md) to apply `WebUrl` to S3 and push links, then start both services through SSM. The production proxy uses the local API over the host network.

### Session Manager and power controls

There is no key pair or inbound SSH. Once the instance is online in Systems Manager, use Session Manager in the Sydney console or the CLI with the Session Manager plugin installed.

```powershell
$id = aws cloudformation describe-stacks --stack-name rajai-mode --region ap-southeast-2 --query "Stacks[0].Outputs[?OutputKey=='InstanceId'].OutputValue | [0]" --output text
if ($LASTEXITCODE -ne 0 -or $id -notlike 'i-*') { throw "Server output missing." }
aws ssm start-session --target $id --region ap-southeast-2
```

Run `.\infra\server-stop.ps1` to stop compute and `.\infra\server-start.ps1` to resume it. Both wait for the EC2 state. Application startup can take longer. The Elastic IP and origin DNS stay assigned across stops. Storage and public IPv4 charges continue while stopped. Keep `DeployServer=true` when stopping temporarily. Setting it to false removes the instance, its root disk, security groups and address.

## Print API settings

After deployment succeeds, use the backend virtual environment.

```powershell
.\api\.venv\Scripts\python.exe .\infra\outputs_to_env.py rajai-mode
```

The stack name defaults to `rajai-mode`. The script prints eight lines for `api/.env` and leaves files unchanged. Set `STORE=dynamo` in `api/.env` to use the tables. Keep the scheduler poller disabled on laptops.

## Diagnose a failed deployment

Stop on missing credentials, an AWS Free plan restriction, an explicit deny or a service control policy error. Keep the exact error. A stack in `UPDATE_ROLLBACK_COMPLETE` can be updated in place. For a policy denial, record the blocked resource and action and do not retry. For other failures, inspect the events.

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
