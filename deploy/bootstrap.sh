#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 server (an AWS Lightsail instance) for the public demo.
#
#   sudo bash bootstrap.sh <static-ip> '<ci public key: ssh-ed25519 AAAA... secondread-ci>' [site]
#
# site defaults to <ip-with-dashes>.sslip.io, a hostname that resolves to the IP, so Caddy can get
# a TLS certificate without buying a domain. Steps (deploy/README.md has the whole runbook):
#   1. system updates, unattended upgrades, a 2 GB swap file
#   2. SSH: keys only, no root login
#   3. Docker Engine and the compose plugin from Docker's apt repository
#   4. a `deploy` user in the docker group, with this repository cloned in its home
#   5. the CI key in deploy's authorized_keys, able to run deploy/deploy.sh and nothing else
#   6. .env (mode 600) with SITE_ADDRESS; you add OPENROUTER_API_KEY yourself, never on a
#      command line (shell history)
# It prints the DEPLOY_KNOWN_HOSTS line for GitHub. Safe to run again.
set -euo pipefail

REPO_URL="https://github.com/SachiK0thari/secondread-options.git"
DEPLOY_USER="deploy"

main() {
	[[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 2; }
	local ip="${1:-}" ci_key="${2:-}" site="${3:-}"
	[[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: $0 <static-ip> '<ci public key>' [site]" >&2; exit 2; }
	[[ "$ci_key" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+( .*)?$ ]] || { echo "the CI key must be an ssh-ed25519 public key" >&2; exit 2; }
	site="${site:-${ip//./-}.sslip.io}"

	echo "== 1. updates, unattended upgrades, swap"
	export DEBIAN_FRONTEND=noninteractive
	apt-get update -q
	apt-get upgrade -yq
	apt-get install -yq ca-certificates curl git unattended-upgrades
	dpkg-reconfigure -f noninteractive unattended-upgrades
	if ! swapon --show | grep -q /swapfile; then
		fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
		grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
	fi

	echo "== 2. SSH: keys only, no root login"
	cat > /etc/ssh/sshd_config.d/60-secondread.conf <<-'EOF'
		PasswordAuthentication no
		KbdInteractiveAuthentication no
		PermitRootLogin no
	EOF
	sshd -t && systemctl reload ssh

	echo "== 3. Docker Engine and compose"
	if ! command -v docker >/dev/null; then
		install -m 0755 -d /etc/apt/keyrings
		curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
		chmod a+r /etc/apt/keyrings/docker.asc
		echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
			> /etc/apt/sources.list.d/docker.list
		apt-get update -q
		apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
	fi
	systemctl enable --now docker

	echo "== 4. the deploy user and the repository"
	id "$DEPLOY_USER" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$DEPLOY_USER"
	usermod -aG docker "$DEPLOY_USER"
	local home="/home/$DEPLOY_USER" app="/home/$DEPLOY_USER/secondread-options"
	[[ -d "$app/.git" ]] || sudo -u "$DEPLOY_USER" git clone --quiet "$REPO_URL" "$app"

	echo "== 5. the CI key: deploy/deploy.sh only"
	install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "$home/.ssh"
	printf 'restrict,command="%s/deploy/deploy.sh" %s\n' "$app" "$ci_key" > "$home/.ssh/authorized_keys"
	chown "$DEPLOY_USER:$DEPLOY_USER" "$home/.ssh/authorized_keys"
	chmod 600 "$home/.ssh/authorized_keys"

	echo "== 6. .env"
	if [[ ! -f "$app/.env" ]]; then
		install -m 600 -o "$DEPLOY_USER" -g "$DEPLOY_USER" /dev/null "$app/.env"
		cat > "$app/.env" <<-EOF
			# Public demo settings (docker-compose.prod.yml sets the modes and blanks market-data keys).
			SITE_ADDRESS=$site
			# Paste the deployment's own OpenRouter key here, one with a credit limit:
			OPENROUTER_API_KEY=
		EOF
	fi

	echo
	echo "Done. Next:"
	echo "  1. sudo -u $DEPLOY_USER nano $app/.env    # fill in OPENROUTER_API_KEY"
	echo "  2. sudo -u $DEPLOY_USER $app/deploy/deploy.sh \$(sudo -u $DEPLOY_USER git -C $app rev-parse origin/main)"
	echo "  3. open https://$site"
	echo
	echo "GitHub secrets (deploy/README.md):"
	echo "  DEPLOY_HOST          $ip"
	echo "  DEPLOY_KNOWN_HOSTS   $ip $(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"
	echo "  SITE_URL (variable)  https://$site"
}

main "$@"
