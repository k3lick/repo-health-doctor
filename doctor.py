"""repo-health-doctor CLI.

  python3 doctor.py audit <repo-path> [--json FILE] [--html FILE]
  python3 doctor.py fix <repo-path> [--fixes a,b] [--apply]
  python3 doctor.py serve [--port N]

`fix` is a DRY RUN unless --apply is given. Fixes land only on the
branch `health-doctor/fixes` — never on main, never auto-merged.
"""

import argparse
import json
import sys

import ai
import checks
import fixes
import server as server_mod


def cmd_audit(args):
    if not fixes.is_git_repo(args.path):
        print(f"error: not a git repository: {args.path}", file=sys.stderr)
        return 2
    report = checks.audit_repo(args.path)
    report, note = ai.explain_findings(report)
    report["ai_note"] = note
    report["available_fixes"] = fixes.available_fixes(report)
    s = report["summary"]
    print(f"repo: {report['repo']}")
    print(f"critical {s['critical']} · high {s['high']} · "
          f"medium {s['medium']} · low {s['low']}")
    for f in report["findings"]:
        loc = f["file"] + (f":{f['line']}" if f["line"] else "")
        print(f"[{f['severity']}] {f['check']}/{f['pattern_type']} {loc}")
        print(f"    {f['message']}")
        if f.get("ai_explanation"):
            print(f"    AI: {f['ai_explanation']}")
    print(note)
    if report["available_fixes"]:
        print("available fixes: " + ", ".join(report["available_fixes"]))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        print(f"JSON report written to {args.json}")
    if args.html:
        with open(args.html, "w", encoding="utf-8") as fh:
            fh.write(server_mod.render_html_report(report))
        print(f"HTML report written to {args.html}")
    return 0


def cmd_fix(args):
    if not fixes.is_git_repo(args.path):
        print(f"error: not a git repository: {args.path}", file=sys.stderr)
        return 2
    report = checks.audit_repo(args.path)
    selected = ([x.strip() for x in args.fixes.split(",") if x.strip()]
                if args.fixes else fixes.available_fixes(report))
    try:
        result = fixes.apply_fixes(args.path, report, selected,
                                   apply=args.apply)
    except fixes.FixError as e:
        print(f"refused: {checks.redact(str(e))}", file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2))
    if result["dry_run"]:
        print("dry run — nothing changed. Re-run with --apply to write "
              f"the fixes on branch {fixes.BRANCH}.")
    return 0


def cmd_serve(args):
    server_mod.load_dotenv()
    if args.port:
        import os
        os.environ["PORT"] = str(args.port)
    server_mod.main()
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="doctor.py",
                                description="Audit a git repo; apply safe "
                                            "fixes on a branch only.")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="audit a repo (read-only)")
    a.add_argument("path")
    a.add_argument("--json", help="also write a JSON report to this file")
    a.add_argument("--html", help="also write an HTML report to this file")
    a.set_defaults(fn=cmd_audit)
    f = sub.add_parser("fix", help="plan or apply fixes (dry-run default)")
    f.add_argument("path")
    f.add_argument("--fixes", help="comma-separated fix ids "
                                   "(default: all available)")
    f.add_argument("--apply", action="store_true",
                   help="actually write the fixes on the branch")
    f.set_defaults(fn=cmd_fix)
    s = sub.add_parser("serve", help="run the web dashboard")
    s.add_argument("--port", type=int)
    s.set_defaults(fn=cmd_serve)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
