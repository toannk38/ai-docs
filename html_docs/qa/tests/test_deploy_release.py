"""Test script đưa gói zip lên branch phát hành (tools/deploy_release.py)."""

from __future__ import annotations

import importlib.util
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "deploy_release.py"


@pytest.fixture(scope="module")
def dep():
    spec = importlib.util.spec_from_file_location("deploy_release", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(tmp_path: Path) -> tuple[Path, Path]:
    """Repo làm việc có 1 commit trên nhánh chính, nối với một remote bare."""
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.name", "Test")
    git(work, "config", "user.email", "test@example.invalid")
    (work / "a.txt").write_text("a", encoding="utf-8")
    git(work, "add", "a.txt")
    git(work, "commit", "-q", "-m", "init")
    git(work, "remote", "add", "origin", str(remote))
    return work, remote


def make_zip(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_default_branch_is_release_yyyymmdd(dep):
    assert dep.default_branch(datetime(2026, 12, 2, 15, 3)) == "release/20261202"


def test_first_deploy_creates_orphan_branch_with_only_the_zip(dep, repos, tmp_path):
    work, remote = repos
    head_before = git(work, "rev-parse", "HEAD")
    zip_path = make_zip(tmp_path, "nab-ai-handbook-20261202-1503.zip", b"zip-1")

    sha = dep.publish_zip(work, zip_path, "release/20261202", remote="origin", push=True)

    assert git(remote, "rev-parse", "refs/heads/release/20261202") == sha
    assert git(work, "ls-tree", "--name-only", sha) == "nab-ai-handbook-20261202-1503.zip"
    assert git(work, "cat-file", "-p", f"{sha}:nab-ai-handbook-20261202-1503.zip") == "zip-1"
    assert "parent" not in git(work, "cat-file", "-p", sha)  # orphan: không dính lịch sử mã nguồn
    # Không đụng nhánh đang làm việc hay working tree
    assert git(work, "rev-parse", "HEAD") == head_before
    assert git(work, "status", "--porcelain") == ""


def test_second_deploy_same_day_replaces_zip_on_top_of_remote(dep, repos, tmp_path):
    work, remote = repos
    first = dep.publish_zip(work, make_zip(tmp_path, "goi-1.zip", b"1"), "release/20261202", remote="origin", push=True)
    git(work, "update-ref", "-d", "refs/heads/release/20261202")  # mô phỏng máy khác chưa có nhánh cục bộ

    second = dep.publish_zip(work, make_zip(tmp_path, "goi-2.zip", b"2"), "release/20261202", remote="origin", push=True)

    assert git(remote, "rev-parse", "refs/heads/release/20261202") == second
    assert git(work, "rev-parse", f"{second}^") == first
    assert git(work, "ls-tree", "--name-only", second) == "goi-2.zip"


def test_no_push_only_updates_local_branch(dep, repos, tmp_path):
    work, remote = repos
    sha = dep.publish_zip(work, make_zip(tmp_path, "goi.zip", b"x"), "release/20261202", remote="origin", push=False)

    assert git(work, "rev-parse", "refs/heads/release/20261202") == sha
    assert git(remote, "branch", "--list") == ""


def test_refuses_branch_that_has_other_files(dep, repos, tmp_path):
    work, _ = repos
    with pytest.raises(dep.DeployError):
        dep.publish_zip(work, make_zip(tmp_path, "goi.zip", b"x"), "main", remote="origin", push=False)
