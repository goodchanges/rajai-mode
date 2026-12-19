# Host the web app on EC2 with CloudFront

Rajai Mode runs Next.js 15, the API and Vexa on one EC2 instance in Sydney.
The web distribution forwards requests to port 3000. Next.js proxies
`/api/backend/*` to `http://127.0.0.1:8000` over the host network. The existing
API distribution continues to serve clients using `ApiUrl`.

Both distributions redirect HTTP viewers to HTTPS, use HTTP to the EC2 origin,
allow all seven HTTP methods, disable caching, and forward viewer requests with
CloudFront setting the origin Host header. Each port has its own security
group that permits only the CloudFront origin-facing prefix list. AWS counts
[each reference as 55 rules](https://docs.aws.amazon.com/vpc/latest/userguide/working-with-aws-managed-prefix-lists.html).

The site is public. All visitors share the demo account and can read meetings
and control the notetaker. Keep meeting data suitable for that audience.
The web proxy adds the key on the server. Keep local environment files private
and avoid printing the server environment, expanded Compose configuration,
or container inspection output.

## Configure the existing Sydney stack

1. From the repository root in PowerShell 7, use AWS CLI credentials for the
   `rajai-mode` stack. Wait until no meeting is active before restarting services.
   Start the instance with `.\infra\server-start.ps1` if it is stopped.
2. Deploy the template, then apply the stack's `WebUrl` to the S3 CORS policy.
   Both scripts pass the current parameter values explicitly. The server script
   keeps the deployed IAM role, checks the EC2 hostname and inspects the change
   set for replacements. Both groups are already attached on the deployed stack.
   If a different stack still has one group, stop before adding a second group.
   Changing the group list can replace the instance and delete the root volume.
   Back up local state and plan recovery before migrating that stack.
   The origin script sets `WebOrigins` to localhost plus
   this distribution so presigned selfie uploads work from both sites.

   ```powershell
   $ErrorActionPreference = 'Stop'
   aws cloudformation validate-template --template-body file://infra/template.yaml --region ap-southeast-2
   if ($LASTEXITCODE -ne 0) { throw 'Template validation failed' }
   .\infra\deploy-server.ps1
   . .\infra\server-common.ps1
   $web = Get-RajaiOutput (Get-RajaiStack 'rajai-mode') 'WebUrl'
   .\infra\update-web-origin.ps1 $web
   Write-Host $web
   ```

3. Push the tested revision to `main` before updating the server. For an initial
   machine setup, follow the [EC2 runbook](../deploy/ec2/RUNBOOK.md#our-services)
   to install Vexa and the root-owned API configuration first.
4. In Systems Manager **Run Command**, select **AWS-RunShellScript** and target
   the stack's `InstanceId`. Replace the placeholder below with the exact
   `WebUrl` from step 2, without a trailing slash. Run as root. This sets the
   domain for push links in place. Repeat after a full `infra/deploy_api.py`
   configuration refresh, which sets the URL back to localhost.

   ```bash
   set +x
   set -eu
   cd /opt/rajai
   origin='https://<distribution>.cloudfront.net'
   printf '%s\n' "$origin" | grep -Eq '^https://[a-z0-9]+\.cloudfront\.net$'
   test -f api/.env
   test ! -L api/.env
   test "$(stat -c '%a:%u' api/.env)" = '600:0'
   test "$(grep -c '^WEB_BASE_URL=' api/.env)" -eq 1
   git pull --ff-only
   sed -i "s|^WEB_BASE_URL=.*$|WEB_BASE_URL=$origin|" api/.env
   grep -Fqx "WEB_BASE_URL=$origin" api/.env
   bash deploy/ec2/update.sh
   docker compose -f deploy/ec2/docker-compose.yml exec -T api python -c \
       'from app.config import get_settings; import sys; assert get_settings().WEB_BASE_URL == sys.argv[1]' "$origin"
   ```

## Deploy later code changes

After pushing to `main`, use SSM to run the following as root. Pulling first
ensures that a change to the update script itself takes effect immediately.

```bash
cd /opt/rajai && git pull --ff-only && bash deploy/ec2/update.sh
```

The script builds both images before recreating the services. Web uses a
multi-stage Node 22 slim build and runs the standalone server as the unprivileged
`node` user. The Docker build excludes local environment files. At startup the
script passes just `API_KEY` from `/opt/rajai/api/.env` to the web service along
with the loopback backend URL configured in Compose. Use the script for updates
so the key is available when Compose starts web. Both services restart on boot
unless explicitly stopped.

## Check the deployment

From the same PowerShell window, expect HTTP 200 for every path, JavaScript
for `/sw.js`, and JSON for the proxy. This prints only response metadata.

```powershell
foreach ($path in '/', '/new', '/settings', '/sw.js', '/api/backend/meetings') {
    $r = Invoke-WebRequest -Uri "$web$path" -MaximumRedirection 0
    Write-Host $path $r.StatusCode $r.Headers['Content-Type']
}
```

Through SSM, check both service health indicators, available RAM, swap and
per-container usage. The host has 2 vCPUs and 8 GiB RAM. Keep it to one bot
at a time. Repeat during a test meeting to measure transcription load.

```bash
cd /opt/rajai
docker compose -f deploy/ec2/docker-compose.yml ps
free -h
docker stats --no-stream
```

Open `WebUrl` in the phone browser and enable notifications in **Settings**
for the new origin. Check a test meeting's selfie upload and tap an alert to
verify that the link opens on this domain. Leave the server running for the demo.
