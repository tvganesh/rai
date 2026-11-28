"""Read settings from a .env file (KEY=VALUE lines) into the environment, before ask.py reads them.

The project's .env holds things like the Anthropic API key, so it is listed in .gitignore and never committed;
.env.example shows what can go in it. A setting already in the environment wins over the file. Only the
names of the settings read are reported, never their values.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, ".env")


def load_env(path=DEFAULT_PATH, environ=None):
    """Set each KEY=VALUE from the file that isn't already set. Returns the names set. A missing file is fine."""
    environ = os.environ if environ is None else environ
    names = []
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return names
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()   # a comment after an unquoted value
        if key and value and key not in environ:
            environ[key] = value
            names.append(key)
    return names
