import pytest

from topple_pipeline import cli


def test_no_arguments_shows_the_overview(capsys):
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    for word in ("doctor", "serve", "precompute", "eval", "FIRST TIME"):
        assert word in out


def test_unknown_command_exits_2_and_names_the_choices(capsys):
    assert cli.main(["nope"]) == 2
    assert "doctor, serve, precompute, eval" in capsys.readouterr().err


@pytest.mark.parametrize("cmd,needle", [("precompute", "examples:"), ("eval", "--dry-run"), ("serve", "--port")])
def test_each_command_has_friendly_help(cmd, needle, capsys):
    try:
        code = cli.main([cmd, "--help"])  # precompute and eval return 0; serve's parser exits
    except SystemExit as e:
        code = e.code
    assert code == 0
    out = capsys.readouterr().out
    assert needle in out and f"topple {cmd}" in out


def test_doctor_flags_a_missing_key_then_passes(monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert cli.main(["doctor"]) == 1
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().out
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "All good" in out and "sk-ant-test" not in out
