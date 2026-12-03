"""Regression tests for issue #27: no command lists saved ghost patches.

`shadowci --help` never mentioned a command for listing the ghost patches
saved under `.shadowci/ghost/`, so a user had to find a ten-character hex
patch file by hand (in scrollback or a file explorer) and pass the full
path to `apply-ghost`. These tests exercise the `ghosts` command and the
`--latest` flag described in the issue's suggested fix, against a real
temporary git repository with hand-placed ghost patches (mirroring the
on-disk layout `shadowci.pipeline.save_ghost_patch` produces).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from shadowci.cli import main

GHOST_DIRNAME = Path(".shadowci") / "ghost"
SIGNALS_PATH = Path(".shadowci") / "signals.json"

APP_PY = (
    "def add(a, b):\n"
    "    return a + b + 1\n"
    "\n"
    "def subtract(a, b):\n"
    "    return a - b - 1\n"
)

READY_ADD_FIX = (
    "--- a/app.py\n"
    "+++ b/app.py\n"
    "@@ -1,3 +1,3 @@\n"
    " def add(a, b):\n"
    "-    return a + b + 1\n"
    "+    return a + b\n"
    " \n"
)

READY_SUBTRACT_FIX = (
    "--- a/app.py\n"
    "+++ b/app.py\n"
    "@@ -4,2 +4,2 @@\n"
    " def subtract(a, b):\n"
    "-    return a - b - 1\n"
    "+    return a - b\n"
)

STALE_ADD_FIX = (
    "--- a/app.py\n"
    "+++ b/app.py\n"
    "@@ -1,3 +1,3 @@\n"
    " def add(a, b):\n"
    "-    return a + b + 999\n"
    "+    return a + b\n"
    " \n"
)


def _write_ghost_patch(
    root: Path,
    digest: str,
    diff: str,
    summary: str,
    files: list[str],
    fingerprint: str | None = None,
    mtime: float | None = None,
) -> Path:
    ghost_dir = root / GHOST_DIRNAME
    ghost_dir.mkdir(parents=True, exist_ok=True)
    patch_path = ghost_dir / f"{digest}.patch"
    patch_path.write_text(diff)
    metadata_path = ghost_dir / f"{digest}.json"
    metadata_path.write_text(
        json.dumps(
            {
                "digest": digest,
                "fingerprint": fingerprint or f"fp-{digest}",
                "summary": summary,
                "files": files,
            }
        )
    )
    if mtime is not None:
        os.utime(patch_path, (mtime, mtime))
        os.utime(metadata_path, (mtime, mtime))
    return patch_path


def _line_mentioning(out: str, needle: str) -> str:
    for line in out.splitlines():
        if needle in line:
            return line
    raise AssertionError(f"no line in output mentions {needle!r}:\n{out}")


def test_ghosts_lists_ready_and_stale_patches(git_repo: Path, capsys):
    (git_repo / "app.py").write_text(APP_PY)
    _write_ghost_patch(
        git_repo, "readyaaa11", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )
    _write_ghost_patch(
        git_repo, "staleaaa11", STALE_ADD_FIX, "a fix that no longer applies", ["app.py"]
    )

    exit_code = main(["ghosts", str(git_repo)])
    out = capsys.readouterr().out

    assert exit_code == 0

    ready_line = _line_mentioning(out, "readyaaa11")
    assert re.search(r"\bready\b", ready_line, re.IGNORECASE)
    assert not re.search(r"\bstale\b", ready_line, re.IGNORECASE)
    assert "fix the off-by-one in add" in ready_line
    assert "app.py" in ready_line

    stale_line = _line_mentioning(out, "staleaaa11")
    assert re.search(r"\bstale\b", stale_line, re.IGNORECASE)


def test_ghosts_clean_removes_only_stale_patches_and_records_no_signal(
    git_repo: Path, capsys
):
    (git_repo / "app.py").write_text(APP_PY)
    ready_patch = _write_ghost_patch(
        git_repo, "readybbb22", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )
    stale_patch = _write_ghost_patch(
        git_repo, "stalebbb22", STALE_ADD_FIX, "a fix that no longer applies", ["app.py"]
    )

    exit_code = main(["ghosts", str(git_repo), "--clean"])
    capsys.readouterr()

    assert exit_code == 0
    assert ready_patch.exists()
    assert ready_patch.with_suffix(".json").exists()
    assert not stale_patch.exists()
    assert not stale_patch.with_suffix(".json").exists()
    assert not (git_repo / SIGNALS_PATH).exists()


def test_apply_ghost_latest_applies_the_newest_ready_patch(
    git_repo: Path, capsys, monkeypatch
):
    (git_repo / "app.py").write_text(APP_PY)
    older = _write_ghost_patch(
        git_repo,
        "readyccc01",
        READY_ADD_FIX,
        "fix add",
        ["app.py"],
        fingerprint="fix-add",
        mtime=1_700_000_000,
    )
    newer = _write_ghost_patch(
        git_repo,
        "readyccc02",
        READY_SUBTRACT_FIX,
        "fix subtract",
        ["app.py"],
        fingerprint="fix-subtract",
        mtime=1_700_000_100,
    )

    monkeypatch.chdir(git_repo)
    exit_code = main(["apply-ghost", "--latest"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "applied" in out

    app_contents = (git_repo / "app.py").read_text()
    assert "return a + b + 1" in app_contents  # add fix NOT applied
    assert "return a - b\n" in app_contents  # subtract fix applied
    assert "return a - b - 1" not in app_contents

    assert not newer.exists()  # the applied (newest) patch is removed
    assert older.exists()  # the untouched (older) patch is left alone

    signals_path = git_repo / SIGNALS_PATH
    assert signals_path.exists()
    assert "fix-subtract" in signals_path.read_text()
    assert "fix-add" not in signals_path.read_text()


def test_apply_ghost_latest_reports_clearly_when_none_is_ready(
    git_repo: Path, capsys, monkeypatch
):
    (git_repo / "app.py").write_text(APP_PY)
    stale_patch = _write_ghost_patch(
        git_repo, "staleccc03", STALE_ADD_FIX, "a fix that no longer applies", ["app.py"]
    )

    monkeypatch.chdir(git_repo)
    exit_code = main(["apply-ghost", "--latest"])
    captured = capsys.readouterr()

    assert exit_code == 1
    combined = captured.out + captured.err
    assert re.search(r"\bready\b", combined, re.IGNORECASE)

    # nothing was touched: the unreadied patch is left exactly as it was
    assert stale_patch.exists()
    assert (git_repo / "app.py").read_text() == APP_PY
    assert not (git_repo / SIGNALS_PATH).exists()


def test_apply_ghost_accepts_the_bare_digest_shadowci_ghosts_prints(
    git_repo: Path, capsys, monkeypatch
):
    """Issue #78: `shadowci ghosts` prints only the bare ten-character
    digest for each saved patch, but passing that exact string to
    apply-ghost failed with "no such patch file" because the resolver
    never looked in `.shadowci/ghost/` for a bare digest — it only
    resolved paths against the current working directory."""
    (git_repo / "app.py").write_text(APP_PY)
    _write_ghost_patch(
        git_repo, "readyddd01", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )

    monkeypatch.chdir(git_repo)
    main(["ghosts"])
    ghosts_out = capsys.readouterr().out
    digest_line = _line_mentioning(ghosts_out, "readyddd01")
    printed_digest = digest_line.split()[0]
    assert printed_digest == "readyddd01"

    exit_code = main(["apply-ghost", printed_digest])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    assert "applied" in captured.out

    app_contents = (git_repo / "app.py").read_text()
    assert "return a + b\n" in app_contents
    assert "return a + b + 1" not in app_contents

    signals_path = git_repo / SIGNALS_PATH
    assert signals_path.exists()
    assert "fp-readyddd01" in signals_path.read_text()


def test_reject_ghost_accepts_the_bare_digest_shadowci_ghosts_prints(
    git_repo: Path, capsys, monkeypatch
):
    """Same resolver bug as apply-ghost (issue #78): reject-ghost is
    backed by the same `_resolve_ghost_target` helper."""
    (git_repo / "app.py").write_text(APP_PY)
    patch_path = _write_ghost_patch(
        git_repo, "readyddd02", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )

    monkeypatch.chdir(git_repo)
    exit_code = main(["reject-ghost", "readyddd02"])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    assert not patch_path.exists()

    signals_path = git_repo / SIGNALS_PATH
    assert signals_path.exists()
    assert "fp-readyddd02" in signals_path.read_text()


def test_ignore_ghost_accepts_the_bare_digest_shadowci_ghosts_prints(
    git_repo: Path, capsys, monkeypatch
):
    """Same resolver bug as apply-ghost (issue #78): ignore-ghost is
    backed by the same `_resolve_ghost_target` helper."""
    (git_repo / "app.py").write_text(APP_PY)
    patch_path = _write_ghost_patch(
        git_repo, "readyddd03", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )

    monkeypatch.chdir(git_repo)
    exit_code = main(["ignore-ghost", "readyddd03"])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    # ignore leaves the patch on disk, unapplied
    assert patch_path.exists()

    signals_path = git_repo / SIGNALS_PATH
    assert signals_path.exists()
    assert "fp-readyddd03" in signals_path.read_text()


def test_apply_ghost_latest_honors_an_explicit_path_argument(
    git_repo: Path, capsys, monkeypatch, tmp_path
):
    """Issue #79: `apply-ghost --latest <path>` must act on the ghost
    patch directory under <path>, even when invoked from an unrelated
    current directory. Previously argparse filled the first declared
    positional (`patch_file`) with the path argument, `--latest` ignored
    `patch_file` entirely, and the command silently operated on `.`
    (the unrelated cwd) instead."""
    (git_repo / "app.py").write_text(APP_PY)
    _write_ghost_patch(
        git_repo, "readyeee01", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )

    unrelated_dir = tmp_path / "elsewhere"
    unrelated_dir.mkdir()
    monkeypatch.chdir(unrelated_dir)

    exit_code = main(["apply-ghost", "--latest", str(git_repo)])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    assert "applied" in captured.out

    app_contents = (git_repo / "app.py").read_text()
    assert "return a + b\n" in app_contents
    assert "return a + b + 1" not in app_contents


def test_reject_ghost_latest_honors_an_explicit_path_argument(
    git_repo: Path, capsys, monkeypatch, tmp_path
):
    """Same resolver bug as apply-ghost (issue #79): reject-ghost is
    backed by the same `_resolve_ghost_target` helper, so `--latest
    <path>` from an unrelated cwd must target <path>, not `.`."""
    (git_repo / "app.py").write_text(APP_PY)
    patch_path = _write_ghost_patch(
        git_repo, "readyeee02", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )

    unrelated_dir = tmp_path / "elsewhere"
    unrelated_dir.mkdir()
    monkeypatch.chdir(unrelated_dir)

    exit_code = main(["reject-ghost", "--latest", str(git_repo)])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    assert not patch_path.exists()

    signals_path = git_repo / SIGNALS_PATH
    assert signals_path.exists()
    assert "fp-readyeee02" in signals_path.read_text()


def test_ignore_ghost_latest_honors_an_explicit_path_argument(
    git_repo: Path, capsys, monkeypatch, tmp_path
):
    """Same resolver bug as apply-ghost (issue #79): ignore-ghost is
    backed by the same `_resolve_ghost_target` helper, so `--latest
    <path>` from an unrelated cwd must target <path>, not `.`."""
    (git_repo / "app.py").write_text(APP_PY)
    patch_path = _write_ghost_patch(
        git_repo, "readyeee03", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )

    unrelated_dir = tmp_path / "elsewhere"
    unrelated_dir.mkdir()
    monkeypatch.chdir(unrelated_dir)

    exit_code = main(["ignore-ghost", "--latest", str(git_repo)])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    # ignore leaves the patch on disk, unapplied
    assert patch_path.exists()

    signals_path = git_repo / SIGNALS_PATH
    assert signals_path.exists()
    assert "fp-readyeee03" in signals_path.read_text()


def test_apply_ghost_still_accepts_a_full_relative_path(git_repo: Path, capsys, monkeypatch):
    """The suggested fix must keep accepting a full/relative path as-is
    so existing callers and tests are unaffected."""
    (git_repo / "app.py").write_text(APP_PY)
    _write_ghost_patch(
        git_repo, "readyddd04", READY_ADD_FIX, "fix the off-by-one in add", ["app.py"]
    )

    monkeypatch.chdir(git_repo)
    exit_code = main(["apply-ghost", str(GHOST_DIRNAME / "readyddd04.patch")])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    assert "applied" in captured.out
