"""repo-health-doctor: audit checks.

Pure-stdlib audit engine. Every finding reports file + line + pattern type
only. Detected secret VALUES are never stored in a finding, never printed,
and never returned by the API — snippets are redacted before they leave
this module.
"""

import os
import re

MAX_FILE_BYTES = 1_000_000
MAX_FILES = 5000
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".tox"}

# ---------------------------------------------------------------------------
# Redaction (also shipped to audited repos as redact.py by the fix applier)
# ---------------------------------------------------------------------------

_SECRET_PATTERNS = [
    ("bearer-token", re.compile(r"(?i)Bearer\s+[A-Za-z0-9._\-+/=]{8,}")),
    ("openai-style-key", re.compile(r"sk-[A-Za-z0-9_\-]{16,}")),
    ("github-token", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("github-fine-grained-token", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private-key-block", re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
        r"[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
    ("private-key-header", re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
]

_GENERIC_CREDENTIAL = re.compile(
    r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)"
    r"(\s*[:=]\s*)[\"']?[^\"'\s,;]{4,}[\"']?")


def redact(text):
    """Replace anything that looks like a secret with ***REDACTED***."""
    if not text:
        return text
    out = text
    for _name, pat in _SECRET_PATTERNS:
        out = pat.sub("***REDACTED***", out)
    out = _GENERIC_CREDENTIAL.sub(r"\1\2***REDACTED***", out)
    return out


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

_RISKY_PATTERNS = [
    ("eval-call", re.compile(r"\beval\s*\(")),
    ("exec-call", re.compile(r"\bexec\s*\(")),
    ("shell-true", re.compile(r"\bshell\s*=\s*True\b")),
    ("os-system", re.compile(r"\bos\.system\s*\(")),
    ("pickle-load", re.compile(r"\bpickle\.loads?\s*\(")),
    ("unsafe-yaml-load", re.compile(r"\byaml\.load\s*\(")),
    ("tls-verify-disabled", re.compile(r"\bverify\s*=\s*False\b")),
    ("tls-cert-none", re.compile(r"\bCERT_NONE\b")),
    ("tls-hostname-check-off", re.compile(r"\bcheck_hostname\s*=\s*False\b")),
]

_HARDCODED_CREDENTIAL = re.compile(
    r"(?i)\b\w*(?:API_KEY|SECRET|PASSWORD|PASSWD|TOKEN)\w*\s*=\s*[\"'][^\"']{4,}[\"']")

_ENV_VAR_USE = re.compile(
    r"""(?:os\.environ(?:\.get)?\s*[\[(]\s*["']|os\.getenv\s*\(\s*["']|"""
    r"""environ\.get\s*\(\s*["'])([A-Z][A-Z0-9_]{2,})["']""")

SEVERITY = {
    "secret-scan": "critical",
    "risky-patterns": "high",
    "hardcoded-config": "high",
    "missing-tests": "medium",
    "missing-env-example": "low",
    "no-ci": "low",
    "no-readme-install": "low",
}


def _finding(check, pattern_type, path, line, snippet, message):
    return {
        "check": check,
        "severity": SEVERITY[check],
        "pattern_type": pattern_type,
        "file": path,
        "line": line,
        "snippet": redact(snippet.strip())[:200] if snippet else "",
        "message": message,
    }


def _iter_files(root):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            count += 1
            if count > MAX_FILES:
                return
            full = os.path.join(dirpath, name)
            try:
                if os.path.getsize(full) > MAX_FILE_BYTES:
                    continue
                with open(full, "rb") as fh:
                    raw = fh.read()
            except OSError:
                continue
            if b"\x00" in raw:  # binary
                continue
            yield os.path.relpath(full, root), raw.decode("utf-8", errors="ignore")


def audit_repo(root):
    """Run all checks against the directory at root. Returns a report dict.

    The report contains NO secret values: snippets are redacted and secret
    findings carry only pattern type + location.
    """
    root = os.path.abspath(root)
    findings = []
    env_vars = set()
    has_tests = False
    has_ci = False

    for rel, text in _iter_files(root):
        base = os.path.basename(rel)
        if base.startswith("test_") and base.endswith(".py"):
            has_tests = True
        if "/tests/" in ("/" + rel.replace(os.sep, "/")) and base.endswith(".py"):
            has_tests = True
        if rel.replace(os.sep, "/").startswith(".github/workflows/") and \
                (rel.endswith(".yml") or rel.endswith(".yaml")):
            has_ci = True

        for m in _ENV_VAR_USE.finditer(text):
            env_vars.add(m.group(1))

        lines = text.splitlines()
        for i, line in enumerate(lines, start=1):
            for ptype, pat in _SECRET_PATTERNS:
                if ptype == "private-key-block":
                    continue  # header pattern covers the location finding
                if pat.search(line):
                    findings.append(_finding(
                        "secret-scan", ptype, rel, i, line,
                        f"Possible {ptype} in source (value redacted). "
                        "Move it to an environment variable and rotate it."))
            for ptype, pat in _RISKY_PATTERNS:
                if pat.search(line):
                    if ptype == "unsafe-yaml-load" and "SafeLoader" in line:
                        continue
                    findings.append(_finding(
                        "risky-patterns", ptype, rel, i, line,
                        f"Risky pattern: {ptype}. Review before trusting "
                        "untrusted input here."))
            if _HARDCODED_CREDENTIAL.search(line):
                findings.append(_finding(
                    "hardcoded-config", "hardcoded-credential-assignment",
                    rel, i, line,
                    "Credential-looking value assigned as a string literal "
                    "(value redacted). Read it from the environment instead."))

    if not has_tests:
        findings.append(_finding(
            "missing-tests", "no-tests", "", 0, "",
            "No test files found (no tests/ directory with .py files and "
            "no test_*.py)."))
    if env_vars and not os.path.exists(os.path.join(root, ".env.example")):
        findings.append(_finding(
            "missing-env-example", "no-env-example", "", 0, "",
            f"Code reads {len(env_vars)} environment variable(s) but there "
            "is no .env.example documenting them."))
    if not has_ci:
        findings.append(_finding(
            "no-ci", "no-ci-workflow", "", 0, "",
            "No CI workflow found under .github/workflows/."))
    readme = os.path.join(root, "README.md")
    readme_ok = False
    if os.path.exists(readme):
        try:
            with open(readme, encoding="utf-8", errors="ignore") as fh:
                readme_ok = bool(re.search(r"(?im)^#{1,6}\s+.*install", fh.read()))
        except OSError:
            readme_ok = False
    if not readme_ok:
        findings.append(_finding(
            "no-readme-install", "no-readme-install-section", "README.md", 0, "",
            "README.md is missing or has no install section."))

    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda f: (order[f["severity"]], f["file"], f["line"]))
    summary = {sev: 0 for sev in order}
    for f in findings:
        summary[f["severity"]] += 1
    return {
        "repo": root,
        "findings": findings,
        "summary": summary,
        "env_vars_detected": sorted(env_vars),
        "checks_run": sorted(SEVERITY),
        "note": ("Regex-based checks: findings are candidates for review and "
                 "can false-positive. Secret values are never included."),
    }
