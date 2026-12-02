from topple_pipeline.config import load_env_file


def test_reads_keys_skips_comments_and_strips_quotes(tmp_path, monkeypatch):
    for k in ("T_A", "T_B", "T_C", "T_D"):
        monkeypatch.delenv(k, raising=False)
    f = tmp_path / ".env"
    f.write_text('# comment\nT_A=one\nexport T_B="two words"\n\nT_C=\nnot a line\nT_D = \'x=y\'\n')
    assert load_env_file(str(f)) == 3
    import os
    assert (os.environ["T_A"], os.environ["T_B"], os.environ["T_D"]) == ("one", "two words", "x=y")
    assert "T_C" not in os.environ  # an empty value is not set


def test_real_environment_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("T_E", "real")
    f = tmp_path / ".env"
    f.write_text("T_E=file\n")
    assert load_env_file(str(f)) == 0
    import os
    assert os.environ["T_E"] == "real"


def test_missing_file_is_fine(tmp_path):
    assert load_env_file(str(tmp_path / "nope")) == 0
