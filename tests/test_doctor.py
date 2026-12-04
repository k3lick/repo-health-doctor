"""repo-health-doctor test suite (unittest, stdlib only).

Covers: every check detects its planted issue; secret values never
appear in JSON/HTML/CLI output; dry-run changes nothing; fixes land
on branch health-doctor/fixes and NOT on main; dirty-tree refusal;
server API smoke test.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests", "fixtures"))

import ai  # noqa: E402
import checks  # noqa: E402
import fixes  # noqa: E402
import make_fixture  # noqa: E402
import server as server_mod  # noqa: E402


def git(root, *args):
    return subprocess.run(["git", "-C", root, *args], check=True,
                          capture_output=True, text=True).stdout.strip()


class FixtureCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rhd-test-")
        self.repo = make_fixture.make_fixture(os.path.join(self.tmp, "repo"))
        self.main_sha = git(self.repo, "rev-parse", "main")

    def patterns(self, report, check):
        return {f["pattern_type"] for f in report["findings"]
                if f["check"] == check}


class TestChecks(FixtureCase):
    def test_secret_patterns_detected(self):
        report = checks.audit_repo(self.repo)
        got = self.patterns(report, "secret-scan")
        for want in ("openai-style-key", "github-token",
                     "github-fine-grained-token", "bearer-token",
                     "aws-access-key", "private-key-header"):
            self.assertIn(want, got, f"missing detection: {want}")

    def test_risky_patterns_detected(self):
        report = checks.audit_repo(self.repo)
        got = self.patterns(report, "risky-patterns")
        for want in ("eval-call", "exec-call", "shell-true", "os-system",
                     "pickle-load", "unsafe-yaml-load",
                     "tls-verify-disabled"):
            self.assertIn(want, got, f"missing detection: {want}")

    def test_structural_checks_detected(self):
        report = checks.audit_repo(self.repo)
        present = {f["check"] for f in report["findings"]}
        for want in ("missing-tests", "missing-env-example", "no-ci",
                     "no-readme-install", "hardcoded-config"):
            self.assertIn(want, present, f"missing check: {want}")
        self.assertIn("MY_APP_TOKEN", report["env_vars_detected"])
        self.assertIn("OTHER_SETTING", report["env_vars_detected"])

    def test_secret_values_never_in_output(self):
        report = checks.audit_repo(self.repo)
        blobs = [json.dumps(report), server_mod.render_html_report(report)]
        cli = subprocess.run(
            [sys.executable, os.path.join(ROOT, "doctor.py"), "audit",
             self.repo], capture_output=True, text=True)
        blobs.append(cli.stdout + cli.stderr)
        for blob in blobs:
            for secret in make_fixture.ALL_FAKE_SECRETS:
                self.assertNotIn(secret, blob,
                                 "secret value leaked into output!")
        # the redacted marker should be present instead
        self.assertIn("***REDACTED***", blobs[0])

    def test_clean_repo_has_no_critical(self):
        clean = os.path.join(self.tmp, "clean")
        os.makedirs(os.path.join(clean, "tests"))
        os.makedirs(os.path.join(clean, ".github", "workflows"))
        with open(os.path.join(clean, "main.py"), "w") as fh:
            fh.write("print('hello')\n")
        with open(os.path.join(clean, "tests", "test_main.py"), "w") as fh:
            fh.write("import unittest\n")
        with open(os.path.join(clean, ".github", "workflows", "t.yml"),
                  "w") as fh:
            fh.write("name: t\n")
        with open(os.path.join(clean, "README.md"), "w") as fh:
            fh.write("# Clean\n\n## Install\n\nRun it.\n")
        report = checks.audit_repo(clean)
        self.assertEqual(report["summary"]["critical"], 0)
        self.assertEqual(report["summary"]["high"], 0)
        self.assertEqual(report["findings"], [])


class TestFixes(FixtureCase):
    def test_dry_run_changes_nothing(self):
        report = checks.audit_repo(self.repo)
        result = fixes.apply_fixes(self.repo, report,
                                   fixes.available_fixes(report),
                                   apply=False)
        self.assertTrue(result["dry_run"])
        self.assertIsNone(result["commit"])
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(git(self.repo, "rev-parse", "main"), self.main_sha)
        self.assertEqual(git(self.repo, "branch", "--list",
                             fixes.BRANCH), "")
        self.assertFalse(os.path.exists(os.path.join(self.repo,
                                                     ".env.example")))

    def test_fixes_land_on_branch_not_main(self):
        report = checks.audit_repo(self.repo)
        result = fixes.apply_fixes(self.repo, report,
                                   fixes.available_fixes(report),
                                   apply=True)
        self.assertFalse(result["dry_run"])
        self.assertTrue(result["commit"])
        # main is untouched
        self.assertEqual(git(self.repo, "rev-parse", "main"), self.main_sha)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        for rel in (".env.example", "redact.py",
                    os.path.join("tests", "test_smoke.py"),
                    os.path.join(".github", "workflows", "tests.yml")):
            self.assertFalse(os.path.exists(os.path.join(self.repo, rel)),
                             f"{rel} leaked onto main")
        # branch has the files
        git(self.repo, "checkout", fixes.BRANCH)
        for rel in (".env.example", "redact.py",
                    os.path.join("tests", "test_smoke.py"),
                    os.path.join(".github", "workflows", "tests.yml")):
            self.assertTrue(os.path.exists(os.path.join(self.repo, rel)),
                            f"{rel} missing on branch")
        with open(os.path.join(self.repo, ".env.example")) as fh:
            env_example = fh.read()
        self.assertIn("MY_APP_TOKEN=", env_example)
        for secret in make_fixture.ALL_FAKE_SECRETS:
            self.assertNotIn(secret, env_example)

    def test_generated_redact_helper_works(self):
        report = checks.audit_repo(self.repo)
        fixes.apply_fixes(self.repo, report, ["add-redaction-helper"],
                          apply=True)
        git(self.repo, "checkout", fixes.BRANCH)
        spec = importlib.util.spec_from_file_location(
            "generated_redact", os.path.join(self.repo, "redact.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        masked = mod.redact("key is " + make_fixture.FAKE_SK + " ok")
        self.assertNotIn(make_fixture.FAKE_SK, masked)
        self.assertIn("***REDACTED***", masked)

    def test_generated_smoke_test_passes_on_clean_entry(self):
        clean = os.path.join(self.tmp, "smoke-clean")
        os.makedirs(clean)
        git(clean, "init", "-b", "main")
        git(clean, "config", "user.email", "t@example.com")
        git(clean, "config", "user.name", "T")
        with open(os.path.join(clean, "main.py"), "w") as fh:
            fh.write("print('hi')\n")
        git(clean, "add", ".")
        git(clean, "commit", "-m", "init")
        report = checks.audit_repo(clean)
        fixes.apply_fixes(clean, report, ["add-smoke-tests"], apply=True)
        git(clean, "checkout", fixes.BRANCH)
        out = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            cwd=clean, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_dirty_tree_refused(self):
        with open(os.path.join(self.repo, "app.py"), "a") as fh:
            fh.write("\n# uncommitted change\n")
        report = checks.audit_repo(self.repo)
        with self.assertRaises(fixes.FixError):
            fixes.apply_fixes(self.repo, report, ["add-env-example"],
                              apply=True)

    def test_existing_file_skipped_not_overwritten(self):
        with open(os.path.join(self.repo, "redact.py"), "w") as fh:
            fh.write("# mine, do not touch\n")
        git(self.repo, "add", "redact.py")
        git(self.repo, "commit", "-m", "add my redact")
        report = checks.audit_repo(self.repo)
        result = fixes.apply_fixes(self.repo, report,
                                   ["add-redaction-helper"], apply=True)
        self.assertEqual(result["actions"], [])
        self.assertEqual(len(result["skipped"]), 1)
        with open(os.path.join(self.repo, "redact.py")) as fh:
            self.assertEqual(fh.read(), "# mine, do not touch\n")


class TestServer(FixtureCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server_mod.ThreadingHTTPServer(
            ("127.0.0.1", 0), server_mod.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def _req(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_healthz_and_dashboard(self):
        code, body = self._req("GET", "/healthz")
        self.assertEqual(code, 200)
        self.assertIn('"status": "ok"', body)
        code, body = self._req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("repo-health-doctor", body)

    def test_audit_api_json_and_html_no_secrets(self):
        code, body = self._req("POST", "/api/audit", {"path": self.repo})
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertGreater(data["summary"]["critical"], 0)
        self.assertIn("add-env-example", data["available_fixes"])
        for secret in make_fixture.ALL_FAKE_SECRETS:
            self.assertNotIn(secret, body)
        code, body = self._req(
            "GET", "/api/report.html?path=" +
            urllib.parse.quote(self.repo))
        self.assertEqual(code, 200)
        self.assertIn("secret-scan", body)
        for secret in make_fixture.ALL_FAKE_SECRETS:
            self.assertNotIn(secret, body)

    def test_fix_api_dry_run_default(self):
        code, body = self._req("POST", "/api/fix",
                               {"path": self.repo,
                                "fixes": ["add-env-example"]})
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertTrue(data["dry_run"])
        self.assertEqual(git(self.repo, "branch", "--list",
                             fixes.BRANCH), "")

    def test_validation(self):
        code, _ = self._req("POST", "/api/audit", {"path": "/nonexistent/x"})
        self.assertEqual(code, 400)
        code, _ = self._req("POST", "/api/audit", {})
        self.assertEqual(code, 400)
        plain = os.path.join(self.tmp, "not-a-repo")
        os.makedirs(plain)
        code, _ = self._req("POST", "/api/audit", {"path": plain})
        self.assertEqual(code, 400)


class TestAI(unittest.TestCase):
    def test_ai_off_without_key(self):
        old = os.environ.pop("OPENAI_API_KEY", None)
        try:
            self.assertFalse(ai.ai_enabled())
            report = {"findings": [{"pattern_type": "eval-call"}]}
            _r, note = ai.explain_findings(report)
            self.assertIn("off", note)
            self.assertNotIn("ai_explanation", report["findings"][0])
        finally:
            if old is not None:
                os.environ["OPENAI_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()
