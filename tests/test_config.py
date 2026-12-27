from pathlib import Path

from shadowci.config import ShadowCIConfig, load_config


def test_defaults_are_sensible(tmp_path: Path):
    config = load_config(tmp_path)
    assert config.project_root == tmp_path
    assert config.shadow_path == tmp_path / ".shadowci" / "shadow"
    assert ".py" in config.watch_extensions
    assert config.debounce_seconds > 0
    assert config.idle_seconds > config.debounce_seconds
    assert config.provider == "scripted"
    assert config.interruption_threshold > 0
    assert config.interruption_min_signals >= 1
    # Issue #72: a hanging check must not block watch/radar forever, so
    # every check subprocess gets a default timeout out of the box.
    assert config.check_timeout_seconds == 60


def test_load_config_reads_toml_overrides(tmp_path: Path):
    (tmp_path / "shadowci.toml").write_text(
        "[shadowci]\n"
        'shadow_dir = "custom/shadow"\n'
        "debounce_seconds = 1.5\n"
        "idle_seconds = 5.0\n"
        'provider = "claude-headless"\n'
        'watch_extensions = [".py", ".ts"]\n'
        "interruption_threshold = 0.5\n"
        "interruption_min_signals = 3\n"
        "check_timeout_seconds = 15\n"
    )
    config = load_config(tmp_path)
    assert config.shadow_path == tmp_path / "custom" / "shadow"
    assert config.debounce_seconds == 1.5
    assert config.idle_seconds == 5.0
    assert config.provider == "claude-headless"
    assert config.watch_extensions == (".py", ".ts")
    assert config.interruption_threshold == 0.5
    assert config.interruption_min_signals == 3
    assert config.check_timeout_seconds == 15


def test_local_provider_model_and_base_url_default_to_the_documented_values(
    tmp_path: Path,
):
    """Issue #87: the README documents `provider = "local"` as a way to talk
    to a local model server, with "qwen2.5-coder" at
    "http://localhost:11434" as the out-of-the-box behavior. Those values
    must be reachable through `ShadowCIConfig`, not just as Python
    constructor defaults buried in `LocalModelProvider.__init__`, so that
    overriding them (below) and leaving them alone are both config-driven.
    """
    config = load_config(tmp_path)
    assert config.local_model == "qwen2.5-coder"
    assert config.local_base_url == "http://localhost:11434"


def test_load_config_reads_local_provider_overrides(tmp_path: Path):
    """Issue #87: a user running a different Ollama tag or a server on a
    different host/port must be able to say so in `shadowci.toml` -- there
    is no CLI flag for this and editing ShadowCI's own source is not a
    supported way to configure it."""
    (tmp_path / "shadowci.toml").write_text(
        "[shadowci]\n"
        'provider = "local"\n'
        'local_model = "codellama"\n'
        'local_base_url = "http://localhost:9999"\n'
    )
    config = load_config(tmp_path)
    assert config.provider == "local"
    assert config.local_model == "codellama"
    assert config.local_base_url == "http://localhost:9999"


def test_should_watch_respects_extension_and_ignore_dirs():
    config = ShadowCIConfig(watch_extensions=(".py",), ignore_dirs=("node_modules",))
    assert config.should_watch(Path("src/app.py")) is True
    assert config.should_watch(Path("src/app.ts")) is False
    assert config.should_watch(Path("node_modules/pkg/index.py")) is False


def test_should_watch_allows_everything_when_no_extensions_configured():
    config = ShadowCIConfig(watch_extensions=())
    assert config.should_watch(Path("README.md")) is True
