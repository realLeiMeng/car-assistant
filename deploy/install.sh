#!/bin/bash
# Install or update car-assistant as a systemd service (proposal 6, 8 M4).
#
#   deploy/install.sh                      code, units and the service user; timer left as it is
#   deploy/install.sh --config C --env E   also copy config.yaml and .env into the state directory
#   deploy/install.sh --enable             also enable the 07:00 timer
#   deploy/install.sh --worktree           deploy the working tree (uncommitted changes) instead of HEAD
#
# Re-run after `git pull` to deploy the new code. Installs the committed HEAD unless --worktree.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
CODE=/opt/car-assistant
STATE=/var/lib/car-assistant
USER_=car-assistant
CONFIG= ENVFILE= ENABLE= WORKTREE=
while [ $# -gt 0 ]; do
    case "$1" in
        --config) CONFIG=$2; shift 2 ;;
        --env) ENVFILE=$2; shift 2 ;;
        --enable) ENABLE=1; shift ;;
        --worktree) WORKTREE=1; shift ;;
        *) echo "unknown option: $1" >&2; exit 1 ;;
    esac
done

id "$USER_" >/dev/null 2>&1 || sudo useradd --system --home-dir "$STATE" --shell /usr/sbin/nologin "$USER_"
sudo install -d -o "$USER_" -g "$USER_" -m 700 "$STATE"

# Code: the committed HEAD, swapped in whole so a run never sees half an update.
tmp=$(mktemp -d)
if [ -n "$WORKTREE" ]; then   # tracked and new files; git-ignored ones (config, .env, data/) never
    (cd "$REPO" && git ls-files -z --cached --others --exclude-standard | tar --null -T - -c) | tar -x -C "$tmp"
else
    git -C "$REPO" archive HEAD | tar -x -C "$tmp"
fi
for secret in config.yaml .env; do [ ! -e "$tmp/$secret" ] || { echo "refusing: $secret in the code tree" >&2; exit 1; }; done
sudo rm -rf "$CODE.new" && sudo mv "$tmp" "$CODE.new"
sudo chown -R root:root "$CODE.new" && sudo chmod -R a+rX,go-w "$CODE.new"
sudo rm -rf "$CODE.old"; [ -d "$CODE" ] && sudo mv "$CODE" "$CODE.old"
sudo mv "$CODE.new" "$CODE" && sudo rm -rf "$CODE.old"
echo "code: $CODE ($(git -C "$REPO" describe --tags --always --dirty))"

if [ -n "$CONFIG" ]; then
    sudo install -o "$USER_" -g "$USER_" -m 600 "$CONFIG" "$STATE/config.yaml"
    if sudo grep -Eq '^\s*(env|db|evidence_dir|photo_dir|preview|lock|templates_dir):\s*/' "$STATE/config.yaml"; then
        echo "warning: $STATE/config.yaml has absolute paths; the service can only use paths inside $STATE" >&2
    fi
fi
[ -n "$ENVFILE" ] && sudo install -o "$USER_" -g "$USER_" -m 600 "$ENVFILE" "$STATE/.env"

sudo install -m 644 "$REPO/deploy/car-assistant.service" "$REPO/deploy/car-assistant.timer" /etc/systemd/system/
sudo install -m 755 "$REPO/deploy/car-assistant" /usr/local/bin/car-assistant
sudo systemctl daemon-reload
[ -n "$ENABLE" ] && sudo systemctl enable --now car-assistant.timer
systemctl list-timers car-assistant.timer --no-pager || true
