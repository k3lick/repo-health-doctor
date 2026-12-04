"""repo-health-doctor server: dashboard + JSON API (stdlib only).

Binds 127.0.0.1:8765 by default (HOST/PORT via .env). Localhost only by
design — no authentication. All log lines and error messages are redacted.
"""

import html
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import ai
import checks
import fixes

ROOT = os.path.dirname(os.path.abspath(__file__))
MAX_BODY = 64 * 1024


def load_dotenv(path=None):
    """Load .env with setdefault semantics; never overrides, never prints."""
    path = path or os.path.join(ROOT, ".env")
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                if k and all(c.isalnum() or c == "_" for c in k):
                    os.environ.setdefault(k, v.strip().strip('"').strip("'"))
    except OSError:
        pass


def log(msg):
    print(checks.redact(str(msg)), flush=True)


def render_html_report(report):
    rows = []
    for f in report["findings"]:
        loc = f["file"] + (f":{f['line']}" if f["line"] else "")
        expl = f.get("ai_explanation", "")
        rows.append(
            f"<tr><td>{html.escape(f['severity'])}</td>"
            f"<td>{html.escape(f['check'])}</td>"
            f"<td>{html.escape(f['pattern_type'])}</td>"
            f"<td>{html.escape(loc)}</td>"
            f"<td>{html.escape(f['message'])}"
            + (f"<br><em>AI: {html.escape(expl)}</em>" if expl else "")
            + f"<br><code>{html.escape(f['snippet'])}</code></td></tr>")
    s = report["summary"]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>repo-health-doctor report</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;background:#0d1117;color:#e6edf3}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #30363d;padding:.4rem;text-align:left;vertical-align:top}}
code{{color:#f0b429;word-break:break-all}}</style></head><body>
<h1>repo-health-doctor report</h1>
<p>Repo: <code>{html.escape(report['repo'])}</code></p>
<p>Critical: {s['critical']} · High: {s['high']} · Medium: {s['medium']} · Low: {s['low']}</p>
<p><em>{html.escape(report['note'])}</em></p>
<table><tr><th>Severity</th><th>Check</th><th>Pattern</th><th>Location</th><th>Finding</th></tr>
{''.join(rows) or '<tr><td colspan="5">No findings.</td></tr>'}
</table></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "repo-health-doctor/1.0"

    def log_message(self, fmt, *args):  # redacted, minimal
        log(f"{self.command} {self.path} -> {fmt % args}")

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("request body too large")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode() or "{}")

    def _repo_path(self, data):
        path = (data.get("path") or "").strip()
        if not path:
            raise ValueError("path is required")
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            raise ValueError(f"not a directory: {path}")
        if not fixes.is_git_repo(path):
            raise ValueError(f"not a git repository: {path}")
        return path

    def do_GET(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/":
                with open(os.path.join(ROOT, "web", "index.html"),
                          encoding="utf-8") as fh:
                    self._send(200, fh.read(), "text/html; charset=utf-8")
            elif parsed.path == "/healthz":
                self._send(200, {"status": "ok", "ai_enabled": ai.ai_enabled()})
            elif parsed.path == "/api/report.html":
                qs = parse_qs(parsed.query)
                path = self._repo_path({"path": (qs.get("path") or [""])[0]})
                report = checks.audit_repo(path)
                report, note = ai.explain_findings(report)
                report["ai_note"] = note
                self._send(200, render_html_report(report),
                           "text/html; charset=utf-8")
            else:
                self._send(404, {"error": "not found"})
        except ValueError as e:
            self._send(400, {"error": checks.redact(str(e))})
        except Exception as e:  # never leak internals or secrets
            self._send(500, {"error": checks.redact(f"internal error: {e}")})

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            data = self._body_json()
            if parsed.path == "/api/audit":
                path = self._repo_path(data)
                report = checks.audit_repo(path)
                report, note = ai.explain_findings(report)
                report["ai_note"] = note
                report["available_fixes"] = fixes.available_fixes(report)
                self._send(200, report)
            elif parsed.path == "/api/fix":
                path = self._repo_path(data)
                selected = data.get("fixes") or []
                if not isinstance(selected, list) or \
                        not all(isinstance(x, str) for x in selected):
                    raise ValueError("fixes must be a list of fix ids")
                apply = data.get("dry_run", True) is False
                report = checks.audit_repo(path)
                result = fixes.apply_fixes(path, report, selected, apply=apply)
                self._send(200, result)
            else:
                self._send(404, {"error": "not found"})
        except ValueError as e:
            self._send(400, {"error": checks.redact(str(e))})
        except fixes.FixError as e:
            self._send(409, {"error": checks.redact(str(e))})
        except Exception as e:
            self._send(500, {"error": checks.redact(f"internal error: {e}")})


def main():
    load_dotenv()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8765"))
    server = ThreadingHTTPServer((host, port), Handler)
    log(f"repo-health-doctor listening on http://{host}:{port} "
        f"(AI explanations: {'on' if ai.ai_enabled() else 'off'})")
    server.serve_forever()


if __name__ == "__main__":
    main()
