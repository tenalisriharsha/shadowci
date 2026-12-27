"""Regression tests for issue #87: `provider = "local"` is documented
(README Quick Start / How It Works) as a way to point ShadowCI at a local
model server, but `create_provider` always built `LocalModelProvider()`
with zero arguments -- so the only model name and server URL that could
ever be used in a real `shadowci watch`/`radar`/`doctor` run were the
Python constructor defaults in `LocalModelProvider.__init__`
("qwen2.5-coder" at "http://localhost:11434"), no matter what
`shadowci.toml` said. These tests drive the same orchestration function
`shadowci watch`/`radar` use (`pipeline.run_checks_and_maybe_escalate`
with the real `create_provider`), with a local-provider server call faked
out at the `urllib.request.urlopen` boundary, and check the HTTP request
that was actually sent -- not an implementation detail of how the fix
wires the config through.
"""

from __future__ import annotations

import io
import json
import subprocess
import urllib.request
from pathlib import Path

from shadowci import pipeline
from shadowci.config import load_config
from shadowci.events import ChangeKind, ChangeSet, FileChangeEvent
from shadowci.providers import create_provider as real_create_provider
from shadowci.shadow_worktree import ShadowWorktree


def _commit_tests_dir(git_repo: Path) -> None:
    subprocess.run(
        ["git", "add", "tests"], cwd=git_repo, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "commit", "-q", "-m", "add tests"],
        cwd=git_repo,
        check=True,
        capture_output=True,
    )


def _sync_changeset(config, git_repo: Path, content: str):
    live_file = git_repo / "app.py"
    live_file.write_text(content)
    changeset = ChangeSet(
        events=(FileChangeEvent(path=live_file, kind=ChangeKind.MODIFIED),)
    )
    worktree = ShadowWorktree(config)
    worktree.sync(list(changeset.events))
    return worktree, changeset


def test_local_provider_uses_the_configured_model_and_server_url(
    git_repo: Path, monkeypatch
):
    (git_repo / "shadowci.toml").write_text(
        "[shadowci]\n"
        'provider = "local"\n'
        'local_model = "codellama"\n'
        'local_base_url = "http://localhost:9999"\n'
    )
    config = load_config(git_repo)
    assert config.shadow_dir == Path(".shadowci/shadow")

    (git_repo / "tests").mkdir()
    (git_repo / "tests" / "test_app.py").write_text(
        "from app import add\n\n\ndef test_app():\n    assert add(2, 3) == 5\n"
    )
    _commit_tests_dir(git_repo)

    worktree, changeset = _sync_changeset(
        config, git_repo, "def add(a, b):\n    return a + b + 1\n"
    )

    requests_seen: list[dict] = []

    class _FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

    def _fake_urlopen(request, timeout):
        payload = json.loads(request.data)
        requests_seen.append({"model": payload["model"], "url": request.full_url})
        return _FakeResponse(
            json.dumps({"response": "not a real diff"}).encode("utf-8")
        )

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    pipeline.run_checks_and_maybe_escalate(
        changeset, worktree, config, real_create_provider
    )

    # The local provider must have actually been called (this is not a
    # config-only check): both `write_regression_test` and `propose_fix`
    # go through `_complete`, so there are at least two recorded requests.
    assert len(requests_seen) >= 2
    for seen in requests_seen:
        assert seen["model"] == "codellama"
        assert seen["url"] == "http://localhost:9999/api/generate"


def test_local_provider_defaults_are_unchanged_when_not_overridden(
    git_repo: Path, monkeypatch
):
    """Acceptance criterion: the documented default behavior (qwen2.5-coder
    at http://localhost:11434) must still be what runs when `shadowci.toml`
    doesn't set `local_model`/`local_base_url` at all."""
    config = load_config(git_repo)
    assert config.provider == "scripted"
    config.provider = "local"

    (git_repo / "tests").mkdir()
    (git_repo / "tests" / "test_app.py").write_text(
        "from app import add\n\n\ndef test_app():\n    assert add(2, 3) == 5\n"
    )
    _commit_tests_dir(git_repo)

    worktree, changeset = _sync_changeset(
        config, git_repo, "def add(a, b):\n    return a + b + 1\n"
    )

    requests_seen: list[dict] = []

    class _FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

    def _fake_urlopen(request, timeout):
        payload = json.loads(request.data)
        requests_seen.append({"model": payload["model"], "url": request.full_url})
        return _FakeResponse(
            json.dumps({"response": "not a real diff"}).encode("utf-8")
        )

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    pipeline.run_checks_and_maybe_escalate(
        changeset, worktree, config, real_create_provider
    )

    assert len(requests_seen) >= 2
    for seen in requests_seen:
        assert seen["model"] == "qwen2.5-coder"
        assert seen["url"] == "http://localhost:11434/api/generate"
