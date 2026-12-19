#!/usr/bin/env bash
# Run as root through SSM. The two arguments identify a temporary S3 object.
set +x
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 2 ]]
[[ $1 =~ ^[a-z0-9.-]+$ && $2 =~ ^deploy/api-[0-9a-f]{32}$ ]]
dest=/opt/rajai/api/.env
tmp=$(mktemp "$dest.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT

# Use the instance role in the just-built image. Only curl receives the signed
# URL via stdin. Disable Docker logging for this one-shot credential handoff.
docker run --rm --log-driver=none --network host --entrypoint python \
    rajai-api:local -c '
import boto3, sys
from botocore.config import Config
client = boto3.client("s3", region_name="ap-southeast-2", config=Config(signature_version="s3v4"))
url = client.generate_presigned_url("get_object", Params={"Bucket":sys.argv[1], "Key":sys.argv[2]},
                                    ExpiresIn=300)
print("url = \"" + url + "\"")
' "$1" "$2" 2>/dev/null |
    curl -q --silent --fail --proto '=https' --max-time 45 --output "$tmp" --config -

grep -Eq '^API_KEY=[^[:space:]]+' "$tmp"
grep -Fxq 'STORE=dynamo' "$tmp"
if grep -Eq '^(AWS_(ACCESS_KEY_ID|SECRET_ACCESS_KEY|SESSION_TOKEN|PROFILE)|VEXA_API_KEY)=' "$tmp"; then
    exit 1
fi
cd /opt/vexa/deploy/compose
curl -qfs --retry 12 --retry-delay 3 --retry-connrefused --max-time 5 \
    http://127.0.0.1:18056/health >/dev/null
key=$(ADMIN_TOKEN="$(sed -n 's/^ADMIN_TOKEN=//p' .env)" make -s provision-token 2>/dev/null)
[[ $key =~ ^vxa_[[:alnum:]_-]+$ ]]
printf 'X-API-Key: %s\n' "$key" |
    curl -qfs --max-time 15 -H @- http://127.0.0.1:18056/bots/status >/dev/null
printf 'VEXA_API_KEY=%s\n' "$key" >> "$tmp"
unset key
chown root:root "$tmp"
chmod 600 "$tmp"
mv -T -- "$tmp" "$dest"
test "$(stat -c '%a:%U' "$dest")" = 600:root
