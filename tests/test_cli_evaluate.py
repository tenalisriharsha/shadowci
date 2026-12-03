import json
from pathlib import Path

from shadowci.cli import main


def test_evaluate_runs_the_built_in_suite_and_reports_metrics(capsys):
    exit_code = main(["evaluate"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "off-by-one-operator [bug]: DETECTED" in out
    assert "clean-rename [clean]: SILENT (correct)" in out
    assert "precision" in out
    assert "false interruption rate" in out
    assert "accept rate" in out
    assert "mean detection latency" in out
    assert "reverted_user_change" in out
    assert "reverted_committed_work" in out


def test_evaluate_save_dir_writes_scenario_json_without_running(tmp_path: Path, capsys):
    save_dir = tmp_path / "scenarios"

    exit_code = main(["evaluate", "--save-dir", str(save_dir)])
    out = capsys.readouterr().out

    assert exit_code == 0
    written = sorted(save_dir.glob("*.json"))
    # Issue #36 adds two crash-type scenarios (garbage-code,
    # garbage-code-import-error) to the built-in suite, growing it from 5 to 7.
    # Issue #53 adds one more (committed-feature-then-bug), growing it to 8.
    # Issue #51 adds the intentional-behavior-change ("ask") scenario, growing it to 9.
    assert len(written) == 9
    assert "wrote" in out
    assert (save_dir / "intentional-behavior-change.json") in written

    data = json.loads(written[0].read_text())
    assert "session" in data
    assert "bug_expected" in data


def test_evaluate_replays_a_single_saved_scenario(tmp_path: Path, capsys):
    save_dir = tmp_path / "scenarios"
    main(["evaluate", "--save-dir", str(save_dir)])
    capsys.readouterr()

    scenario_path = save_dir / "off-by-one-operator.json"
    exit_code = main(["evaluate", "--scenario", str(scenario_path)])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "off-by-one-operator [bug]: DETECTED" in out
    assert "scenarios run           : 1" in out


def test_evaluate_reports_the_garbage_code_scenarios_as_detected(capsys):
    # Issue #36: a crash-type scenario (broken code, not a logic bug) must
    # still show up in the default `evaluate` run and be detected, so it is
    # part of the regression guard issue #37's revert check must not break.
    from shadowci.evaluation.scenarios import (
        garbage_code_import_error_scenario,
        garbage_code_scenario,
    )

    exit_code = main(["evaluate"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert f"{garbage_code_scenario().session.name} [bug]: DETECTED" in out
    assert f"{garbage_code_import_error_scenario().session.name} [bug]: DETECTED" in out


def test_evaluate_reports_the_intentional_behavior_change_scenario_as_a_correct_ask(capsys):
    # Issue #51: the default suite must exercise the "ask" scenario and
    # report it as a correct ask, not mislabel it as an ordinary "clean"
    # scenario that merely stayed silent.
    exit_code = main(["evaluate"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "intentional-behavior-change [ask]: QUESTION (correct)" in out
    assert "reverted_user_change    : 0" in out


def test_evaluate_reports_reverted_committed_work(capsys):
    # Issue #62: the harness has computed EvaluationReport.reverted_committed_work
    # since issue #53 (see tests/test_evaluation_commit_step.py), but the CLI's
    # suite-report path never printed it, so the metric the README documents
    # for the committed-feature-then-bug scenario never reached users.
    exit_code = main(["evaluate"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "reverted_committed_work" in out
    assert "reverted_committed_work : 0" in out


def test_evaluate_repeat_reports_policy_convergence(capsys):
    exit_code = main(["evaluate", "--repeat", "4"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "replaying 'off-by-one-operator' 4 time(s)" in out
    assert "iteration 1: verified, policy stays silent" in out
    assert "the policy started surfacing this kind of fix from iteration 3 onward" in out


def test_evaluate_scenario_with_repeat_on_a_multi_edit_scenario_fails_cleanly(tmp_path: Path, capsys):
    # Issue #81: --scenario places no restriction on which saved scenario is
    # passed, but --repeat only supports single-edit scenarios. Combining
    # --scenario with a saved multi-edit scenario (e.g.
    # committed-feature-then-bug, which has 2 edits) must not let the
    # harness's bare ValueError escape as a raw traceback; it should be
    # reported the same clean way other CLI-level validation failures are.
    save_dir = tmp_path / "scenarios"
    main(["evaluate", "--save-dir", str(save_dir)])
    capsys.readouterr()

    scenario_path = save_dir / "committed-feature-then-bug.json"
    data = json.loads(scenario_path.read_text())
    assert len(data["session"]["edits"]) == 2

    exit_code = main(["evaluate", "--scenario", str(scenario_path), "--repeat", "2"])
    captured = capsys.readouterr()

    assert exit_code != 0
    assert captured.err.startswith("error:")
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out
