#!/usr/bin/env bash
# Deploy one commit of main on the server, then wait for the UI to be healthy; roll back if not.
#
# Run by the CI deploy key's forced command (.github/workflows/deploy.yml sends the commit sha,
# which arrives in SSH_ORIGINAL_COMMAND), or by hand as the deploy user: deploy/deploy.sh <sha>.
# The key can run nothing else: authorized_keys pins this script (deploy/bootstrap.sh sets it up).
#
# Everything sits inside main(), which bash reads whole before running: `git checkout` below
# replaces this very file, and bash would otherwise read the new version mid-run.
set -euo pipefail

main() {
	local sha="${SSH_ORIGINAL_COMMAND:-${1:-}}"
	if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
		echo "deploy: expected a 40-character commit sha, got '${sha:0:60}'" >&2
		exit 2
	fi

	local repo
	repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
	cd "$repo"
	[[ -f .env ]] || { echo "deploy: $repo/.env is missing (see deploy/bootstrap.sh)" >&2; exit 2; }

	exec 9>/tmp/secondread-deploy.lock
	flock -n 9 || { echo "deploy: another deploy is running" >&2; exit 3; }

	git fetch --quiet origin main
	if ! git merge-base --is-ancestor "$sha" origin/main; then
		echo "deploy: $sha is not on origin/main; refusing" >&2
		exit 2
	fi
	local previous
	previous="$(git rev-parse HEAD)"
	if [[ "$sha" == "$previous" ]] && healthy_now; then
		echo "deploy: $sha is already live"
		return 0
	fi
	# from CI, an older commit means its run finished after a newer one's: keep the newer.
	# By hand (no SSH_ORIGINAL_COMMAND) an older commit is a deliberate rollback.
	if [[ -n "${SSH_ORIGINAL_COMMAND:-}" && "$sha" != "$previous" ]] \
		&& git merge-base --is-ancestor "$sha" "$previous"; then
		echo "deploy: $previous is newer than $sha and already live; nothing to do"
		return 0
	fi

	echo "deploy: $previous -> $sha"
	git checkout --quiet --detach "$sha"
	if up && wait_healthy; then
		docker image prune -f >/dev/null
		echo "deploy: $sha is live"
		return 0
	fi

	echo "deploy: $sha did not become healthy; rolling back to $previous" >&2
	compose logs --tail 80 ui >&2 || true
	git checkout --quiet --detach "$previous"
	up && wait_healthy || echo "deploy: rollback is not healthy either; check the server" >&2
	exit 1
}

compose() {
	docker compose -f docker-compose.yml -f docker-compose.prod.yml "$@"
}

up() {
	compose up -d --build --remove-orphans
}

healthy_now() {
	local id
	id="$(compose ps -q ui 2>/dev/null)" || return 1
	[[ -n "$id" ]] && [[ "$(docker inspect --format '{{.State.Health.Status}}' "$id")" == healthy ]]
}

wait_healthy() {
	# the UI's healthcheck runs every 30 s after a 30 s start period (docker-compose.yml)
	local tries="${DEPLOY_HEALTH_TRIES:-40}"
	while ((tries-- > 0)); do
		healthy_now && return 0
		sleep "${DEPLOY_HEALTH_WAIT:-6}"
	done
	return 1
}

main "$@"
