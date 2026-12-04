"""Build a fixture git repo with PLANTED issues for the test suite.

All "secrets" here are FAKE and constructed dynamically (string joins)
so no literal secret-looking value is committed to this repo's history.
The fixture is created in a temp directory at test time.
"""

import os
import subprocess

# Fake secrets, assembled at runtime — never real credentials.
FAKE_SK = "sk-" + "FAKE" * 6
FAKE_GHP = "ghp_" + "FAKE" * 8
FAKE_PAT = "github_pat_" + "FAKE" * 8
FAKE_BEARER = "Bearer " + "FAKE" * 6
FAKE_AKIA = "AKIA" + "FAKEFAKEFAKEFAKE"
FAKE_KEY_HEADER = "-----BEGIN " + "RSA PRIVATE KEY-----"
ALL_FAKE_SECRETS = [FAKE_SK, FAKE_GHP, FAKE_PAT, FAKE_BEARER, FAKE_AKIA]

APP_PY = f'''
import os
import pickle
import subprocess

import requests
import yaml

API_KEY = "{FAKE_SK}"
TOKEN = "{FAKE_GHP}"
FINE = "{FAKE_PAT}"
AUTH = "{FAKE_BEARER}"
AWS = "{FAKE_AKIA}"
MY_TOKEN = os.environ["MY_APP_TOKEN"]
OTHER = os.getenv("OTHER_SETTING")


def run(user_input, blob, text):
    eval(user_input)
    exec(user_input)
    subprocess.run("ls", shell=True)
    os.system("echo hi")
    pickle.loads(blob)
    yaml.load(text)
    requests.get("https://example.com", verify=False)


{FAKE_KEY_HEADER}
'''


def _git(root, *args):
    subprocess.run(["git", "-C", root, *args], check=True,
                   capture_output=True, text=True)


def make_fixture(root):
    """Create the fixture repo at root (must not exist or be empty)."""
    os.makedirs(root, exist_ok=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "fixture@example.com")
    _git(root, "config", "user.name", "Fixture")
    with open(os.path.join(root, "app.py"), "w") as fh:
        fh.write(APP_PY)
    with open(os.path.join(root, "README.md"), "w") as fh:
        fh.write("# Fixture\n\nNo install section here.\n")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "fixture with planted issues")
    return root
