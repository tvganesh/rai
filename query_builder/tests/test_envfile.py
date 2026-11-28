"""The .env reader: settings such as the Anthropic API key, kept out of git."""
import os
import subprocess
from envfile import ROOT, load_env


def test_reads_settings_without_overriding_the_environment(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# a comment\n\nRAI_ASK_PROVIDER=claude\nexport ANTHROPIC_API_KEY='sk-test'\n"
                 "RAI_ASK_MODEL=\nRAI_ASK_EFFORT=medium   # how hard Claude thinks\nnot a setting\n", encoding="utf-8")
    env = {"RAI_ASK_EFFORT": "low"}
    names = load_env(str(f), env)
    assert env == {"RAI_ASK_PROVIDER": "claude", "ANTHROPIC_API_KEY": "sk-test", "RAI_ASK_EFFORT": "low"}
    assert names == ["RAI_ASK_PROVIDER", "ANTHROPIC_API_KEY"]   # empty values are skipped; the environment wins


def test_missing_file_is_fine(tmp_path):
    assert load_env(str(tmp_path / "nope.env"), {}) == []


def test_env_is_never_committed():
    # the example is committed; a real .env (with the key) must be ignored by git
    assert os.path.exists(os.path.join(ROOT, ".env.example"))
    try:
        r = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT, capture_output=True)
    except FileNotFoundError:
        return   # no git here
    if r.returncode != 128:   # 128: not a git checkout
        assert r.returncode == 0, ".env must be listed in .gitignore"
