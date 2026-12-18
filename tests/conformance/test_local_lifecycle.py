from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
LIFECYCLE_SCRIPTS = ("local-up.sh", "local-down.sh", "local-ports.sh")


def test_lifecycle_scripts_exist_and_are_executable() -> None:
    for name in LIFECYCLE_SCRIPTS:
        path = SCRIPTS_DIR / name
        assert path.is_file(), f"Missing script: {path}"
        assert os.access(path, os.X_OK), f"Script is not executable: {path}"


def test_lifecycle_scripts_help_and_dry_run_work_offline() -> None:
    for name in LIFECYCLE_SCRIPTS:
        path = SCRIPTS_DIR / name
        help_res = subprocess.run(
            ["bash", str(path), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert help_res.returncode == 0, f"{name} --help failed: {help_res.stderr}"
        assert "Uso:" in help_res.stdout

        dry_res = subprocess.run(
            ["bash", str(path), "--dry-run"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert dry_res.returncode == 0, f"{name} --dry-run failed: {dry_res.stderr}"
        assert "[dry-run]" in dry_res.stdout

        bad_res = subprocess.run(
            ["bash", str(path), "--does-not-exist"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert bad_res.returncode == 2, f"{name} should reject unknown flags with exit 2"


def test_local_up_dry_run_includes_clean_and_verify_flags() -> None:
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "local-up.sh"), "--clean", "--verify", "--skip-floci", "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    assert "local-down.sh" in res.stdout
    assert "bootstrap-hub.sh" in res.stdout
    assert "SKIP_FLOCI=1" in res.stdout
    assert "verify-local.sh" in res.stdout


def test_local_down_dry_run_covers_all_cleanup_targets() -> None:
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "local-down.sh"), "--with-floci", "--prune-images", "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    for expected in (
        "valinor-k3s-hub",
        "valinor-k3s-spoke",
        "valinor-local",
        ".kube",
        "floci stop --remove",
        "valinor-portal:local",
        "valinor-keycloak-grant:local",
        "ghcr.io/valinor-platform/reaper:0.1.0",
    ):
        assert expected in res.stdout, f"Expected {expected!r} in local-down.sh --dry-run output"


def test_local_ports_dry_run_exposes_all_panels_and_respects_no_keycloak() -> None:
    res = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "local-ports.sh"), "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    for expected in ("valinor-portal", "argocd-server", "valinor-grafana", "valinor-keycloak", "127.0.0.2"):
        assert expected in res.stdout, f"Expected {expected!r} in local-ports.sh --dry-run output"

    no_kc = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "local-ports.sh"), "--no-keycloak", "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert no_kc.returncode == 0, no_kc.stderr
    assert "valinor-keycloak" not in no_kc.stdout


def test_readme_documents_every_script_in_scripts_dir() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    scripts = sorted(p.name for p in SCRIPTS_DIR.iterdir() if p.is_file())
    assert scripts, "Expected scripts in scripts/"
    for script_name in scripts:
        assert f"scripts/{script_name}" in readme, (
            f"scripts/{script_name} must be documented in README.md"
        )
