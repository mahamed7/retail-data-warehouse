#!/bin/bash
# Turn a new Ubuntu server (22.04 or 24.04) into the shop service. Safe to run again.
#
#   sudo bash deploy/setup.sh
#
# It asks for the web address, the email service and the backup storage, makes the passwords itself, and keeps
# everything in deploy/.env, which only root can read.
set -euo pipefail
cd "$(dirname "$0")"

[ "$(id -u)" = 0 ] || { echo "Run it with sudo."; exit 1; }
# shellcheck source=/dev/null
. /etc/os-release
[ "$ID" = ubuntu ] || { echo "This is written for Ubuntu, not $ID."; exit 1; }

# ask NAME "question" [default]: skipped when the variable is already in the environment.
ask() {
  local name=$1 question=$2 default=${3:-} value
  if [ -z "${!name+set}" ]; then
    local options=()
    [[ $name == *PASSWORD || $name == *KEY ]] && options+=(-s)
    read -r "${options[@]}" -p "$question${default:+ [$default]}: " value
    [[ $name == *PASSWORD || $name == *KEY ]] && echo
    printf -v "$name" %s "${value:-$default}"
  fi
  if [[ ${!name} == *"'"* || ${!name} == *$'\n'* ]]; then
    echo "$name must not contain a single quote." >&2
    exit 1
  fi
}
need() {
  ask "$@"
  [ -n "${!1}" ] || { echo "$1 is needed." >&2; exit 1; }
}
random() { head -c 48 /dev/urandom | base64 | tr -d '\n' | tr '+/' '-_'; }

if [ ! -f .env ]; then
  need DUKAAN_DOMAIN "Web address, for example shops.example.com (it must already point to this server)"
  need DUKAAN_ALERT_EMAIL "Your email address, for alerts"
  need DUKAAN_EMAIL_HOST "Email service: SMTP server" smtp.resend.com
  ask DUKAAN_EMAIL_SECURITY "Email service: starttls, ssl or none" starttls
  ask DUKAAN_EMAIL_PORT "Email service: port (empty for the usual one)"
  ask DUKAAN_EMAIL_USER "Email service: user name" resend
  ask DUKAAN_EMAIL_PASSWORD "Email service: password or API key"
  need DUKAAN_EMAIL_FROM "Emails come from this address" "dukaan@$DUKAAN_DOMAIN"
  echo "Backup storage outside this server, as restic writes it, for example s3:https://s3.example.com/my-bucket."
  ask DUKAAN_BACKUP_REPOSITORY "Backup storage (empty: no backups yet)"
  ask DUKAAN_BACKUP_KEY_ID "Backup storage: key ID"
  ask DUKAAN_BACKUP_KEY "Backup storage: secret key"
  # When this is a new server for an old backup, its password opens it.
  ask DUKAAN_BACKUP_PASSWORD "Password of an existing backup (empty: make a new one)"
  ask DUKAAN_HEARTBEAT_URL "Outside heartbeat, an https address (empty: none)"
  DUKAAN_BACKUP_PASSWORD=${DUKAAN_BACKUP_PASSWORD:-$(random)}
  # shellcheck disable=SC2034 # the loop below uses them by name
  {
    DUKAAN_SECRET_KEY=$(random)
    DUKAAN_POSTGRES_PASSWORD=$(random)
    DUKAAN_WEB_DATABASE_PASSWORD=$(random)
    DUKAAN_IMPORTS_PASSWORD=$(random)
  }
  (
    umask 077
    for name in DUKAAN_DOMAIN DUKAAN_ALERT_EMAIL DUKAAN_EMAIL_HOST DUKAAN_EMAIL_SECURITY DUKAAN_EMAIL_PORT \
      DUKAAN_EMAIL_USER DUKAAN_EMAIL_PASSWORD DUKAAN_EMAIL_FROM DUKAAN_BACKUP_REPOSITORY DUKAAN_BACKUP_KEY_ID \
      DUKAAN_BACKUP_KEY DUKAAN_BACKUP_PASSWORD DUKAAN_HEARTBEAT_URL DUKAAN_SECRET_KEY DUKAAN_POSTGRES_PASSWORD \
      DUKAAN_WEB_DATABASE_PASSWORD DUKAAN_IMPORTS_PASSWORD; do
      printf "%s='%s'\n" "$name" "${!name}"
    done >.env.new
    mv .env.new .env
  )
fi

export DEBIAN_FRONTEND=noninteractive
echo "== Security updates and firewall"
apt-get update -q
apt-get install -qy ca-certificates curl ufw unattended-upgrades
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' >/etc/apt/apt.conf.d/20auto-upgrades
# The port SSH really uses, or the firewall would lock us out.
for port in $( (sshd -T 2>/dev/null || true) | awk '$1 == "port" {print $2}' | grep . || echo 22); do
  ufw allow "$port/tcp"
done
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

if ! docker compose version >/dev/null 2>&1; then
  echo "== Docker"
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
    >/etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -qy docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

if [ -z "$(swapon --noheadings --show)" ] && [ ! -e /swapfile ]; then
  echo "== Swap, so that a large import cannot run the server out of memory"
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  echo "/swapfile none swap sw 0 0" >>/etc/fstab
fi

echo "== The service"
docker compose build
docker compose up -d --remove-orphans
bash wait-until-ready.sh
if docker compose exec -T watch python manage.py watch_service --test; then
  echo "A test alert is on its way to you. If it does not arrive, look in spam and check the email settings."
else
  echo "The test alert could NOT be sent. Check the email settings in deploy/.env, then run this again." >&2
  exit 1
fi
cat <<'TEXT'

Done. Two things only you can do:
  1. Copy deploy/.env to a safe place outside this server. Without DUKAAN_BACKUP_PASSWORD nobody can open the backups.
  2. After the first shop has signed up: sudo bash deploy/restore.sh --list   must show a backup.
TEXT
