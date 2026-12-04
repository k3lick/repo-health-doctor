"""repo-health-doctor: safe fix applier.

Safety model (non-negotiable):
- Fixes are applied ONLY on a new branch `health-doctor/fixes`.
- Never commits to the audited repo's main (or any existing branch).
- Never auto-merges. Never deletes files. All fixes add NEW files only;
  if the target file already exists the fix is skipped and reported.
- Refuses to run on a dirty working tree.
- Dry-run is the default: callers must pass apply=True explicitly.
- After committing, the original branch/HEAD is checked back out.
"""

import os
import subprocess

BRANCH = "health-doctor/fixes"

REDACT_HELPER = '''"""Redaction helper added by repo-health-doctor.

Use redact() on any text before logging or returning it, so tokens and
keys never leak into logs, traces or error messages.
"""

import re

_PATTERNS = [
    re.compile(r"(?i)Bearer\\s+[A-Za-z0-9._\\-+/=]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_\\-]{16,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
               r"[\\s\\S]*?-----END (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
    re.compile(r"(?i)\\b(password|passwd|secret|api[_-]?key|access[_-]?token)"
               r"(\\s*[:=]\\s*)[^\\s,;]{4,}"),
]


def redact(text):
    """Replace anything that looks like a secret with ***REDACTED***."""
    if not text:
        return text
    out = str(text)
    for pat in _PATTERNS:
        out = pat.sub("***REDACTED***", out)
    return out
'''

CI_WORKFLOW = """name: tests

on:
  push:
  pull_request:

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Run tests
        run: python -m unittest discover -s tests -v
"""

SMOKE_TEST = '''"""Starter smoke test added by repo-health-doctor.

Deliberately shallow: it checks the entry point exists and compiles.
It does NOT import the entry point (importing can run code). Extend
this with real tests for your own behaviour.
"""

import os
import py_compile
import unittest

ENTRY_POINT = {entry_point!r}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SmokeTest(unittest.TestCase):
    def test_entry_point_exists(self):
        self.assertTrue(os.path.exists(os.path.join(ROOT, ENTRY_POINT)))

    def test_entry_point_compiles(self):
        py_compile.compile(os.path.join(ROOT, ENTRY_POINT), doraise=True)


if __name__ == "__main__":
    unittest.main()
'''


class FixError(Exception):
    pass


def _git(root, *args, check=True):
    proc = subprocess.run(
        ["git", "-C", root, *args],
        capture_output=True, text=True, timeout=60)
    if check and proc.returncode != 0:
        raise FixError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:300]}")
    return proc


def is_git_repo(root):
    if not os.path.isdir(root):
        return False
    proc = subprocess.run(
        ["git", "-C", root, "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True, timeout=30)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _find_entry_point(root):
    for name in ("main.py", "app.py", "server.py", "__main__.py"):
        if os.path.exists(os.path.join(root, name)):
            return name
    for name in sorted(os.listdir(root)):
        if name.endswith(".py") and not name.startswith("test_"):
            return name
    return "main.py"


def plan_fixes(root, report, selected):
    """Return the list of fix actions for the selected fix ids.

    Each action: {fix, file, content}. Files that already exist are
    reported as skipped, never overwritten.
    """
    root = os.path.abspath(root)
    actions, skipped = [], []
    checks_present = {f["check"] for f in report["findings"]}

    def add(fix, rel, content):
        if os.path.exists(os.path.join(root, rel)):
            skipped.append({"fix": fix, "file": rel,
                            "reason": "file already exists — never overwritten"})
        else:
            actions.append({"fix": fix, "file": rel, "content": content})

    if "add-env-example" in selected:
        names = report.get("env_vars_detected") or []
        body = "# Copy to .env and fill in real values. Never commit .env.\n"
        body += "".join(f"{n}=\n" for n in names) or "# (no env vars detected)\n"
        add("add-env-example", ".env.example", body)
    if "add-redaction-helper" in selected:
        add("add-redaction-helper", "redact.py", REDACT_HELPER)
    if "add-smoke-tests" in selected:
        entry = _find_entry_point(root)
        add("add-smoke-tests", os.path.join("tests", "test_smoke.py"),
            SMOKE_TEST.format(entry_point=entry))
    if "add-ci-workflow" in selected:
        add("add-ci-workflow",
            os.path.join(".github", "workflows", "tests.yml"), CI_WORKFLOW)
    return actions, skipped


def available_fixes(report):
    """Which fix ids make sense for this report."""
    checks_present = {f["check"] for f in report["findings"]}
    out = []
    if "missing-env-example" in checks_present:
        out.append("add-env-example")
    if checks_present & {"secret-scan", "risky-patterns", "hardcoded-config"}:
        out.append("add-redaction-helper")
    if "missing-tests" in checks_present:
        out.append("add-smoke-tests")
    if "no-ci" in checks_present:
        out.append("add-ci-workflow")
    return out


def apply_fixes(root, report, selected, apply=False):
    """Dry-run by default. With apply=True, write fixes on a new branch.

    Returns a result dict. Raises FixError on any safety refusal.
    """
    root = os.path.abspath(root)
    if not is_git_repo(root):
        raise FixError(f"not a git repository: {root}")
    actions, skipped = plan_fixes(root, report, selected)
    result = {
        "dry_run": not apply,
        "branch": BRANCH,
        "actions": [{"fix": a["fix"], "file": a["file"]} for a in actions],
        "skipped": skipped,
        "commit": None,
    }
    if not apply:
        return result
    if not actions:
        result["note"] = "nothing to apply (all selected fixes skipped)"
        return result

    dirty = _git(root, "status", "--porcelain").stdout.strip()
    if dirty:
        raise FixError("working tree is dirty — commit or stash first; "
                       "the doctor never mixes your changes into its commit")
    head = _git(root, "rev-parse", "HEAD", check=False)
    if head.returncode != 0:
        raise FixError("repository has no commits yet — make an initial "
                       "commit first so a branch can be created")
    original = _git(root, "branch", "--show-current").stdout.strip() \
        or head.stdout.strip()
    exists = _git(root, "branch", "--list", BRANCH).stdout.strip()
    if exists:
        raise FixError(f"branch {BRANCH} already exists — review or delete "
                       "it first; the doctor never reuses it silently")

    _git(root, "checkout", "-b", BRANCH)
    try:
        for a in actions:
            full = os.path.join(root, a["file"])
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as fh:
                fh.write(a["content"])
            _git(root, "add", a["file"])
        _git(root, "commit", "-m",
             "health-doctor: safe fixes (env example, redaction helper, "
             "smoke tests, CI) — review before merging")
        result["commit"] = _git(root, "rev-parse", "HEAD").stdout.strip()
    finally:
        _git(root, "checkout", original)
    result["note"] = (f"fixes committed on branch {BRANCH}; "
                      "not merged — review and merge yourself")
    return result
