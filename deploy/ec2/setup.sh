#!/usr/bin/env bash
# Run via sudo from an Ubuntu 24.04 Session Manager shell. Start Vexa separately.
set -euo pipefail

rajai=/opt/rajai
vexa=/opt/vexa
tag=v0.12.28
commit=f1a62fbbdfd2c98cb162582d82c31fe8102acc89

fail() {
    echo "Setup stopped: $*" >&2
    exit 1
}

ensure_swap() {
    # CloudFormation normally creates this at first boot. Never reformat an existing file.
    if [[ ! -e /swapfile ]]; then
        (umask 077; dd if=/dev/zero of=/swapfile bs=1M count=4096 conv=excl status=none)
        mkswap /swapfile
    fi
    [[ -f /swapfile && ! -L /swapfile && $(stat -c %s /swapfile) -ge 4294967296 ]] ||
        fail "Inspect /swapfile. Expected a regular file of at least 4 GiB."
    chmod 600 /swapfile
    grep -q '^/swapfile[[:space:]]' /proc/swaps || swapon /swapfile
    grep -q '^/swapfile[[:space:]]' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    swapon --show
}

install_docker() {
    # https://docs.docker.com/engine/install/ubuntu/#install-using-the-apt-repository
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    systemctl enable --now docker
    docker --version
    local version major
    version=$(docker version --format '{{.Server.Version}}')
    major=${version%%.*}
    [[ $major =~ ^[0-9]+$ && $major -ge 26 ]] || fail "Docker Engine 26+ required. Found $version."
    docker compose version
    usermod -aG docker ubuntu
    usermod -aG docker ssm-user
}

checkout_vexa() {
    local url=https://github.com/Vexa-ai/vexa.git
    if [[ ! -d "$vexa/.git" ]]; then
        git clone --branch "$tag" --depth 1 --single-branch "$url" "$vexa"
    fi
    [[ $(git -C "$vexa" remote get-url origin) == "$url" ]] || fail "Unexpected Vexa origin."
    git -C "$vexa" diff --quiet HEAD -- || fail "Review local Vexa edits first."
    if [[ $(git -C "$vexa" rev-parse HEAD) != "$commit" ]]; then
        git -C "$vexa" fetch --depth 1 origin "refs/tags/$tag"
        [[ $(git -C "$vexa" rev-parse 'FETCH_HEAD^{commit}') == "$commit" ]] ||
            fail "The upstream $tag tag changed."
        git -C "$vexa" checkout --detach "$commit"
    fi
    [[ $(git -C "$vexa" rev-parse HEAD) == "$commit" ]] || fail "Unexpected Vexa revision."
    printf '%s %s\n' "$tag" "$commit" | tee "$rajai/deploy/ec2/VEXA_VERSION"
}

prepare_compose() (
    cd "$vexa/deploy/compose"
    umask 077
    gid=$(stat -c %g /var/run/docker.sock)
    secrets=(ADMIN_TOKEN INTERNAL_API_SECRET VEXA_DISPATCH_SIGNING_KEY NEXTAUTH_SECRET
             DB_PASSWORD MINIO_ACCESS_KEY MINIO_SECRET_KEY VEXA_FLOWS_API_KEY VEXA_FLOWS_TIMELINE_KEY)
    if [[ -L .env || ( -e .env && ! -f .env ) ]]; then
        fail "Expected a regular file at $PWD/.env."
    fi
    if [[ ! -e .env ]]; then
        # Replace published defaults before PostgreSQL initializes. Keep secrets out of argv.
        tmp=$(mktemp .env.XXXXXXXX)
        trap 'rm -f -- "$tmp"' EXIT
        {
            for key in "${secrets[@]}"; do
                value=$(openssl rand -hex 32)
                printf 's|^%s=.*|%s=%s|\n' "$key" "$key" "$value"
            done
            echo "s|^DOCKER_GID=.*|DOCKER_GID=$gid|"
            echo "s|^IMAGE_TAG=.*|IMAGE_TAG=$tag|"
            echo "s|^BROWSER_IMAGE=.*|BROWSER_IMAGE=vexaai/vexa-bot:$tag|"
            echo 's|^RECORDING_ENABLED=.*|RECORDING_ENABLED=false|'
        } | sed -f - .env.example > "$tmp"
        mv "$tmp" .env
    fi
    chmod 600 .env
    for key in "${secrets[@]}"; do
        [[ $(grep -c "^$key=" .env) == 1 ]] || fail "Expected one $key entry in $PWD/.env."
        if ! grep -Eq "^$key=.+" .env || grep -Fqx "$(grep "^$key=" .env.example)" .env; then
            fail "Replace the empty or published $key in $PWD/.env before starting Vexa."
        fi
    done
    for setting in "DOCKER_GID=$gid" "IMAGE_TAG=$tag" "BROWSER_IMAGE=vexaai/vexa-bot:$tag" \
                   "RECORDING_ENABLED=false"; do
        if [[ $(grep -c "^${setting%%=*}=" .env) != 1 ]] || ! grep -Fxq "$setting" .env; then
            fail "Check $setting in $PWD/.env. Existing settings were kept."
        fi
    done
    docker compose -p vexa-v012 -f docker-compose.yml config --quiet
)

[[ $EUID == 0 ]] || fail "Run with sudo bash $rajai/deploy/ec2/setup.sh."
if ! grep -Fxq 'ID=ubuntu' /etc/os-release || ! grep -Fxq 'VERSION_ID="24.04"' /etc/os-release; then
    fail "Use Ubuntu 24.04."
fi
export DEBIAN_FRONTEND=noninteractive
ensure_swap
apt-get update
apt-get install -y ca-certificates curl git make jq ffmpeg python3-venv openssl
git -C "$rajai" pull --ff-only
install_docker
checkout_vexa
prepare_compose
echo "Ready. Follow $rajai/deploy/ec2/RUNBOOK.md from step 2."
echo "Start Vexa with make all, check the gateway, then run the join and leave test."
