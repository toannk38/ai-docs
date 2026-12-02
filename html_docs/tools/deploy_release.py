#!/usr/bin/env python3
"""Đóng gói cẩm nang rồi đưa file zip lên một branch phát hành riêng.

Các bước:
  1. Chạy tools/package_site.py (build + checker + quét rò rỉ + nén zip vào html_docs/dist/)
  2. Tạo commit chỉ chứa đúng file zip đó trên branch release/<yyyymmdd>
     - Lần đầu trong ngày: branch orphan (không dính lịch sử mã nguồn)
     - Đã có branch hôm đó: thêm commit mới thay file zip cũ (lịch sử vẫn giữ các bản trước)
  3. Push branch lên remote (mặc định origin)

Không checkout, không đụng working tree hay branch đang làm việc (dùng lệnh git cấp thấp).

Chạy (từ thư mục gốc repo, Linux/macOS/Windows):
  uv run --no-project python html_docs/tools/deploy_release.py
  uv run --no-project python html_docs/tools/deploy_release.py --branch release/20261202-thu --no-push
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent  # html_docs/
REPO = SITE.parent
PACKAGE = SITE / "tools" / "package_site.py"
ZIP_NAME = "nab-ai-handbook"


class DeployError(RuntimeError):
    pass


def default_branch(now: datetime) -> str:
    return f"release/{now:%Y%m%d}"


def _git(repo: Path, *args: str, input: str | None = None, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=repo, input=input, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise DeployError(f"git {' '.join(args)} lỗi:\n{result.stderr.strip()}")
    return result.stdout.strip()


def _parent(repo: Path, branch: str, remote: str | None) -> str | None:
    """Đỉnh hiện tại của branch: ưu tiên bản trên remote, sau đó bản cục bộ; None nếu chưa có."""
    if remote:
        line = _git(repo, "ls-remote", "--heads", remote, f"refs/heads/{branch}")
        if line:
            _git(repo, "fetch", "-q", remote, f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}")
            return line.split()[0]
    local = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False)
    return local or None


def publish_zip(repo: Path, zip_path: Path, branch: str, remote: str | None = "origin",
                push: bool = True, message: str | None = None) -> str:
    """Commit file zip (một mình nó) lên branch, push nếu cần. Trả về mã commit."""
    if push and not remote:
        raise DeployError("Muốn push thì cần tên remote.")
    parent = _parent(repo, branch, remote)
    if parent:
        names = _git(repo, "ls-tree", "--name-only", parent).splitlines()
        if len(names) > 1 or any(not n.endswith(".zip") for n in names):
            raise DeployError(f"Branch {branch} đang chứa file khác ngoài zip ({', '.join(names[:5])}) — "
                              "không phải branch phát hành, dừng để khỏi ghi đè.")

    blob = _git(repo, "hash-object", "-w", str(zip_path))
    tree = _git(repo, "mktree", input=f"100644 blob {blob}\t{zip_path.name}\n")
    cmd = ["commit-tree", tree, "-m", message or f"Phát hành {zip_path.name}"]
    if parent:
        cmd += ["-p", parent]
    sha = _git(repo, *cmd)
    _git(repo, "update-ref", f"refs/heads/{branch}", sha)
    if push:
        _git(repo, "push", "-q", remote, f"refs/heads/{branch}:refs/heads/{branch}")
    return sha


def _source_note(repo: Path) -> str:
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    short = _git(repo, "rev-parse", "--short", "HEAD")
    note = f"Dựng từ {branch} @ {short}"
    if _git(repo, "status", "--porcelain", "--", "html_docs"):
        note += " (html_docs/ có thay đổi chưa commit)"
    return note


def main(argv: list[str] | None = None) -> int:
    now = datetime.now()
    ap = argparse.ArgumentParser(description="Đóng gói cẩm nang và đưa file zip lên branch phát hành.")
    ap.add_argument("--branch", default=default_branch(now), help="branch đích (mặc định release/<yyyymmdd>)")
    ap.add_argument("--remote", default="origin", help="remote để push (mặc định origin)")
    ap.add_argument("--no-push", action="store_true", help="chỉ tạo commit trên branch cục bộ, không push")
    ap.add_argument("--zip", type=Path, help="dùng file zip có sẵn, bỏ qua bước đóng gói")
    ap.add_argument("--no-build", action="store_true", help="truyền cho package_site.py: không build lại trang")
    ap.add_argument("--no-check", action="store_true", help="truyền cho package_site.py: bỏ qua checker (không khuyến nghị)")
    args = ap.parse_args(argv)

    if args.zip:
        zip_path = args.zip.resolve()
        if not zip_path.is_file():
            print(f"Dừng: không thấy file {zip_path}")
            return 1
    else:
        zip_path = SITE / "dist" / f"{ZIP_NAME}-{now:%Y%m%d-%H%M}.zip"
        cmd = [sys.executable, str(PACKAGE), "--out", str(zip_path)]
        cmd += ["--no-build"] if args.no_build else []
        cmd += ["--no-check"] if args.no_check else []
        if subprocess.run(cmd, cwd=REPO).returncode != 0:
            print("Dừng: đóng gói lỗi, chưa đưa gì lên git.")
            return 1

    try:
        note = _source_note(REPO)
        sha = publish_zip(REPO, zip_path, args.branch, remote=args.remote, push=not args.no_push,
                          message=f"Phát hành {zip_path.name}\n\n{note}")
    except DeployError as exc:
        print(f"Dừng: {exc}")
        return 1

    where = f"{args.remote}/{args.branch}" if not args.no_push else f"{args.branch} (cục bộ, chưa push)"
    print(f"\nĐã đưa {zip_path.name} lên {where}")
    print(f"  commit {sha[:7]} — {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
