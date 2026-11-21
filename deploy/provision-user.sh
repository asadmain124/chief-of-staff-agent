#!/usr/bin/env bash
# Creates one isolated container for one user: own network, own data volume, own secrets directory.
# Usage: deploy/provision-user.sh <user-id> <host-port> [base-dir]
set -euo pipefail
[ "$#" -ge 2 ] || { echo "usage: $0 <user-id> <host-port> [base-dir]"; exit 2; }
user="$1"; port="$2"; base="${3:-/srv/chief-of-staff}"
[[ "$user" =~ ^[a-z0-9][a-z0-9-]{1,40}$ ]] || { echo "user-id: lowercase letters, digits and dashes only"; exit 2; }

root="$base/$user"
[ -e "$root" ] && { echo "$root already exists; refusing to reuse another user's directory"; exit 1; }
umask 077
mkdir -p "$root"/{config/roles,config/signatures,secrets,data,home}

# The access token for this user's approval page. Other secrets (model API key, OAuth client,
# Slack and ClickUp tokens) are written into $root/secrets by your secrets manager, one file each.
head -c 32 /dev/urandom | base64 | tr -d '/+=\n' > "$root/secrets/web-token"
printf 'delivery: drafts\ndrafter: template\n' > "$root/config/cos.yaml"
chown -R 10001:10001 "$root"

docker network create "cos-$user" >/dev/null
docker run -d --name "cos-$user" --restart unless-stopped \
  --network "cos-$user" -p "127.0.0.1:$port:8765" \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --memory 1g --pids-limit 256 \
  -v "$root/config:/config:ro" -v "$root/secrets:/run/secrets:ro" \
  -v "$root/data:/data" -v "$root/home:/home/cos" \
  "${COS_IMAGE:-chief-of-staff:latest}" >/dev/null

echo "container: cos-$user"
echo "next: put role profiles in $root/config/roles (cos onboard), then restart the container"
echo "approval page: http://127.0.0.1:$port/login?token=$(cat "$root/secrets/web-token")"
