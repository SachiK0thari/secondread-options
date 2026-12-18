"""The production deployment files: what a public server may expose, and when CI deploys.

``docker-compose.prod.yml`` overlays ``docker-compose.yml`` on the server. These tests read the
files as data (no Docker, no network) and pin the properties that keep the public site safe:
only Caddy listens on the internet, the UI runs as a hosted demo on synthetic data, no
market-data key reaches any container, and the deploy workflow runs only after CI passed on a
push to ``main``, for exactly the commit CI tested.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
PROD = ROOT / "docker-compose.prod.yml"
CADDYFILE = ROOT / "deploy" / "Caddyfile"
DEPLOY_SH = ROOT / "deploy" / "deploy.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "deploy.yml"
MARKET_KEYS = ("MARKETDATA_TOKEN", "TRADIER_API_KEY", "ALPHAVANTAGE_API_KEY", "FRED_API_KEY")


class _ComposeLoader(yaml.SafeLoader):
    """Compose's ``!reset`` tag (drop a value the base file set) read as a marker."""


def _reset(loader: yaml.SafeLoader, node: yaml.Node) -> dict[str, Any]:
    return {"__reset__": True}


_ComposeLoader.add_constructor("!reset", _reset)


@pytest.fixture(scope="module")
def prod() -> dict[str, Any]:
    data: dict[str, Any] = yaml.load(PROD.read_text(encoding="utf-8"), Loader=_ComposeLoader)
    return data


def _service(prod: dict[str, Any], name: str) -> dict[str, Any]:
    svc: dict[str, Any] = prod["services"][name]
    return svc


# ------------------------------------------------------------------ what listens on the internet
def test_only_caddy_publishes_ports_and_only_http_and_https(prod: dict[str, Any]) -> None:
    caddy = _service(prod, "caddy")
    assert sorted(caddy["ports"]) == ["443:443", "443:443/udp", "80:80"]
    for name in ("ui", "api"):
        assert _service(prod, name)["ports"] == {"__reset__": True}, f"{name} must not publish"


def test_caddy_image_is_pinned_by_digest(prod: dict[str, Any]) -> None:
    assert re.search(r"@sha256:[0-9a-f]{64}$", _service(prod, "caddy")["image"])


def test_caddy_proxies_the_site_to_the_ui_only() -> None:
    text = CADDYFILE.read_text(encoding="utf-8")
    assert "reverse_proxy ui:8501" in text
    assert "api:8000" not in text
    assert "{$SITE_ADDRESS}" in text, "the address comes from .env, not the repository"


def test_the_api_does_not_start_on_the_public_server(prod: dict[str, Any]) -> None:
    """It is not needed by the UI (which runs the graph in-process) and saves memory."""
    assert _service(prod, "api")["profiles"] == ["api"]
    assert _service(prod, "ui")["depends_on"] == {"__reset__": True}


# ------------------------------------------------------------------ what the containers may use
def test_the_ui_is_a_hosted_demo_on_synthetic_data_with_a_live_model(prod: dict[str, Any]) -> None:
    env = _service(prod, "ui")["environment"]
    assert env["OPTIONS_SCOUT_HOSTED_DEMO"] == "1"
    assert env["OPTIONS_SCOUT_DATA_MODE"] == "fixture"
    assert env["OPTIONS_SCOUT_LLM_MODE"] == "live"


@pytest.mark.parametrize("name", ["ui", "scheduler", "api"])
def test_no_market_data_key_reaches_any_container(prod: dict[str, Any], name: str) -> None:
    env = _service(prod, name)["environment"]
    for key in MARKET_KEYS:
        assert env.get(key) == "", f"{name} must blank {key} even if the server's .env sets it"


def test_the_scheduler_never_spends_on_the_model(prod: dict[str, Any]) -> None:
    """Its board refreshes run unattended, outside any visitor's budget."""
    env = _service(prod, "scheduler")["environment"]
    assert env["OPTIONS_SCOUT_LLM_MODE"] == "fixture"
    assert env["OPTIONS_SCOUT_DATA_MODE"] == "fixture"


def test_the_prod_file_merges_cleanly_with_the_base_file(tmp_path: Path) -> None:
    """``docker compose config`` validates the overlay when Docker is installed (no network).

    A throwaway env file replaces the developer's ``.env``, so no real key is ever interpolated
    into the output this test captures.
    """
    env_file = tmp_path / "compose.env"
    env_file.write_text("SITE_ADDRESS=demo.example.org\n", encoding="utf-8")
    try:
        out = subprocess.run(
            ["docker", "compose", "--env-file", str(env_file), "-f", "docker-compose.yml",
             "-f", "docker-compose.prod.yml", "config", "--format", "json"],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
            env={"PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin",
                 "HOME": str(Path.home())},
        )  # fmt: skip
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pytest.skip("docker compose is not available")
    if out.returncode != 0 and "Cannot connect" in out.stderr:
        pytest.skip("docker is not running")
    assert out.returncode == 0, out.stderr
    import json

    merged = json.loads(out.stdout)
    published = {
        name: svc.get("ports", []) for name, svc in merged["services"].items() if svc.get("ports")
    }
    assert set(published) == {"caddy"}, published
    assert "api" not in merged["services"], "the api profile is off by default"


# ------------------------------------------------------------------ when it deploys
@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return data


def test_deploy_runs_only_after_ci_on_main(workflow: dict[str, Any]) -> None:
    trigger = workflow[True]  # YAML reads the bare key ``on`` as True
    assert trigger["workflow_run"]["workflows"] == ["CI"]
    assert trigger["workflow_run"]["types"] == ["completed"]
    assert trigger["workflow_run"]["branches"] == ["main"]
    condition = workflow["jobs"]["deploy"]["if"]
    for clause in (
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert clause in condition


def test_deploys_never_overlap(workflow: dict[str, Any]) -> None:
    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_the_deploy_ships_the_commit_ci_tested(workflow: dict[str, Any]) -> None:
    steps = " ".join(str(s.get("run", "")) for s in workflow["jobs"]["deploy"]["steps"])
    assert "github.event.workflow_run.head_sha" in str(workflow["jobs"]["deploy"])
    assert "StrictHostKeyChecking=yes" in steps, "the server's host key is pinned"


def test_deploy_script_refuses_anything_but_a_commit_sha(tmp_path: Path) -> None:
    """The CI key's forced command passes its argument here; nothing else may get through."""
    for bad in ("", "main", "; rm -rf /", "a" * 39, "A" * 40, "a" * 40 + " x"):
        out = subprocess.run(
            ["bash", str(DEPLOY_SH)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=10,
            env={"PATH": "/usr/bin:/bin", "SSH_ORIGINAL_COMMAND": bad},
        )
        assert out.returncode == 2, (bad, out.stdout, out.stderr)
        assert "expected a 40-character commit sha" in out.stderr


# ------------------------------------------------------------------ deploy.sh, end to end
_FAKE_DOCKER = """#!/usr/bin/env bash
# records each call; `inspect` reports the health the test chose for the commit checked out
echo "$*" >> "$DEPLOY_TEST_LOG"
case "$*" in
  *" ps -q ui"*) echo container-id ;;
  inspect*) sha="$(git -C "$DEPLOY_TEST_REPO" rev-parse HEAD)"
            if grep -qx "$sha" "$DEPLOY_TEST_UNHEALTHY" 2>/dev/null; then echo starting
            else echo healthy; fi ;;
esac
exit 0
"""


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=30
    )
    return out.stdout.strip()


@pytest.fixture
def server(tmp_path: Path) -> dict[str, Any]:
    """A clone of a local 'origin' with three commits on main, as the deploy user's checkout."""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    _git(origin, "config", "user.email", "t@example.org")
    _git(origin, "config", "user.name", "t")
    (origin / "deploy").mkdir()
    (origin / "deploy" / "deploy.sh").write_text(DEPLOY_SH.read_text(encoding="utf-8"))
    shas = []
    for i in range(3):
        (origin / "f.txt").write_text(str(i))
        _git(origin, "add", "-f", "-A", ".")
        _git(origin, "commit", "-q", "-m", f"c{i}")
        shas.append(_git(origin, "rev-parse", "HEAD"))
    clone = tmp_path / "app"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    _git(clone, "checkout", "-q", "--detach", shas[0])
    (clone / ".env").write_text("SITE_ADDRESS=demo.example.org\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("docker", _FAKE_DOCKER), ("flock", "#!/usr/bin/env bash\nexit 0\n")):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    log, unhealthy = tmp_path / "docker.log", tmp_path / "unhealthy"
    log.touch()
    env = {
        "PATH": f"{bin_dir}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "DEPLOY_TEST_LOG": str(log),
        "DEPLOY_TEST_REPO": str(clone),
        "DEPLOY_TEST_UNHEALTHY": str(unhealthy),
        "DEPLOY_HEALTH_TRIES": "2",
        "DEPLOY_HEALTH_WAIT": "0",
    }
    return {"clone": clone, "shas": shas, "env": env, "log": log, "unhealthy": unhealthy}


def _deploy(server: dict[str, Any], sha: str, *, from_ci: bool) -> subprocess.CompletedProcess[str]:
    env = dict(server["env"])
    args = ["bash", str(server["clone"] / "deploy" / "deploy.sh")]
    if from_ci:
        env["SSH_ORIGINAL_COMMAND"] = sha
    else:
        args.append(sha)
    return subprocess.run(args, capture_output=True, text=True, timeout=60, env=env)


def test_a_new_commit_is_checked_out_built_and_checked(server: dict[str, Any]) -> None:
    out = _deploy(server, server["shas"][2], from_ci=True)
    assert out.returncode == 0, out.stderr
    assert _git(server["clone"], "rev-parse", "HEAD") == server["shas"][2]
    calls = server["log"].read_text()
    assert "up -d --build --remove-orphans" in calls
    assert "-f docker-compose.yml -f docker-compose.prod.yml" in calls
    assert "image prune -f" in calls


def test_an_older_commit_from_ci_is_skipped_but_a_manual_rollback_runs(
    server: dict[str, Any],
) -> None:
    assert _deploy(server, server["shas"][2], from_ci=True).returncode == 0
    late = _deploy(server, server["shas"][1], from_ci=True)
    assert late.returncode == 0 and "newer" in late.stdout
    assert _git(server["clone"], "rev-parse", "HEAD") == server["shas"][2]
    rollback = _deploy(server, server["shas"][1], from_ci=False)
    assert rollback.returncode == 0, rollback.stderr
    assert _git(server["clone"], "rev-parse", "HEAD") == server["shas"][1]


def test_an_unhealthy_commit_is_rolled_back(server: dict[str, Any]) -> None:
    server["unhealthy"].write_text(server["shas"][2] + "\n")
    out = _deploy(server, server["shas"][2], from_ci=True)
    assert out.returncode == 1
    assert "rolling back" in out.stderr
    assert _git(server["clone"], "rev-parse", "HEAD") == server["shas"][0]


def test_a_commit_not_on_main_is_refused(server: dict[str, Any]) -> None:
    clone = server["clone"]
    _git(clone, "-c", "user.email=t@example.org", "-c", "user.name=t", "commit", "-q",
         "--allow-empty", "-m", "local only")  # fmt: skip
    stray = _git(clone, "rev-parse", "HEAD")
    out = _deploy(server, stray, from_ci=False)
    assert out.returncode == 2 and "not on origin/main" in out.stderr
    assert "up -d" not in server["log"].read_text()
