# repo-health-doctor

**Live service:** <https://repo-health-doctor.100kelick.workers.dev> — scan
pasted code, or audit any public GitHub repo by URL (`owner/name` or a
full github.com URL). Repo audits fetch the file tree via the GitHub API
and scan text files from raw.githubusercontent.com with the same checks
as the CLI below, plus the structural checks (tests, `.env.example`, CI,
README install section). Caps: 100 files per audit, 512 KB per file;
binaries and vendor directories (`node_modules`, `.git`, …) are skipped,
and the result says so when a cap applies. GitHub's unauthenticated API
limit (60 requests/hour per IP) applies — when it is hit the service
returns a clear error with the reset time; results are cached per
commit. Applying fixes (branch commits) still needs git + filesystem, so
fixes stay self-hosted via the CLI below.

A CLI + web dashboard that audits any local git repo and applies **safe**
fixes — productising a nine-repo backend-hardening run.

- **Audit checks:** secrets in code (Bearer tokens, `sk-` keys, `ghp_` /
  `github_pat_` tokens, `AKIA` keys, private-key blocks — locations only,
  **values are never printed**), risky patterns (`eval`/`exec`,
  `shell=True`, `os.system`, pickle loads, unsafe `yaml.load`, TLS
  verification disabled), hardcoded credential assignments, missing
  tests, missing `.env.example`, no CI workflow, no README install
  section.
- **Safe fixes:** add `.env.example` from detected env var names, add a
  `redact.py` helper, add starter smoke tests, add a CI workflow that
  runs the tests.
- **Output:** JSON report + HTML report, via CLI or the dashboard.
- **Optional AI:** set `OPENAI_API_KEY` (any OpenAI-compatible provider)
  to get a short explanation per finding type — off by default, clearly
  labelled, and the tool works fully with zero keys.

Pure Python standard library — nothing to `pip install`. Requires
`git` on PATH.

## Install

### Termux (Android)

```bash
pkg update -y && pkg install -y git python
git clone https://github.com/k3lick/repo-health-doctor.git
cd repo-health-doctor
bash install.sh
```

Then open <http://127.0.0.1:8765> in your phone browser. Keep Termux
awake (wake-lock) while you use it. Stop with `bash stop.sh`.

### Linux (bash)

```bash
git clone https://github.com/k3lick/repo-health-doctor.git
cd repo-health-doctor
bash install.sh
```

If Python 3 is missing, the script installs it via apt-get. Then open
<http://127.0.0.1:8765>. Stop with `bash stop.sh`.
`bash install.sh --foreground` runs it in the terminal instead.

### macOS

```bash
git clone https://github.com/k3lick/repo-health-doctor.git
cd repo-health-doctor
bash install.sh
```

If Python 3 is missing, the script installs it via Homebrew (or run
`xcode-select --install` first). Then open <http://127.0.0.1:8765>.
Stop with `bash stop.sh`.

### Windows (PowerShell)

```powershell
git clone https://github.com/k3lick/repo-health-doctor.git
cd repo-health-doctor
.\install.ps1
```

Then open <http://127.0.0.1:8765>. Stop with `.\install.ps1 -Stop`
(or `.\stop.ps1`). If PowerShell complains about script execution
policy, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
once. (Python 3 must be on your PATH. The PowerShell scripts were
syntax-reviewed but not executed on the build machine, which has no
PowerShell.)

## Usage

### Dashboard

Start the server (any install command above), open
<http://127.0.0.1:8765>, paste a repo path, run the audit, tick the
fixes you want, and run them. **Dry-run is the default** — tick
"Apply for real" to write anything.

### CLI

```bash
# Audit (read-only). Optional JSON / HTML report files:
python3 doctor.py audit /path/to/repo --json report.json --html report.html

# Plan fixes (dry run — changes nothing):
python3 doctor.py fix /path/to/repo

# Apply selected fixes on the branch:
python3 doctor.py fix /path/to/repo --fixes add-env-example,add-ci-workflow --apply

# Run the dashboard directly:
python3 doctor.py serve --port 8765
```

### API

| Endpoint | What it does |
|---|---|
| `GET /` | web dashboard |
| `GET /healthz` | `{"status":"ok","ai_enabled":bool}` |
| `POST /api/audit` `{"path": "..."}` | JSON report (findings grouped by severity, `available_fixes`) |
| `GET /api/report.html?path=...` | HTML report |
| `POST /api/fix` `{"path": "...", "fixes": [...], "dry_run": true}` | plan or apply fixes (`dry_run` defaults to true) |

## Safety model

- Fixes are applied **only** on a new branch `health-doctor/fixes`.
  The doctor never commits to main (or any existing branch) of the
  audited repo, and never auto-merges — you review and merge yourself.
- **Dry-run by default**, in both the CLI and the API.
- **Never deletes files.** Every fix adds a new file; if the target
  file already exists, the fix is skipped and reported.
- **Never prints a detected secret value.** Findings carry file, line
  and pattern type only; snippets are redacted; logs and error
  messages pass through the same redactor.
- Refuses to run on a dirty working tree, so your uncommitted work is
  never mixed into the doctor's commit.
- Localhost only by design; the server has no authentication. Do not
  expose it beyond your own machine.

## Configuration

Copy `.env.example` to `.env` (the installer does this for you):

- `HOST` / `PORT` — bind address (default `127.0.0.1:8765`).
- `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` — optional AI
  explanations (any OpenAI-compatible provider). Off when the key is
  empty. Keys live only in `.env`, are never committed (`.env` is
  git-ignored), never printed, and are redacted from logs.

## Honest limits

- Checks are **regex-based**: findings are candidates for review and
  can false-positive (e.g. a test fixture with a fake key, or the word
  "eval" in a comment). They are labelled as such in every report.
- The generated smoke test is deliberately shallow (entry point exists
  and compiles; it does not import your code). Extend it.
- The generated CI workflow runs `python -m unittest discover`; if
  your project uses pytest or another runner, edit the workflow.
- Audits cover text files up to 1 MB (binary files are skipped);
  `.git` and common vendor/cache directories are not scanned.
- AI explanations, when enabled, describe finding *types* only — no
  secret values exist in findings, so none are ever sent.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The suite builds a fixture repo with planted issues (fake secrets
assembled at runtime, risky patterns, missing tests/CI/.env.example)
and proves: every check detects its issue, secret values never appear
in JSON/HTML/CLI output, dry-run changes nothing, fixes land on the
branch and not on main, dirty trees are refused, and the API works.

## Files

| File | What it is |
|---|---|
| `server.py` | dashboard + JSON API (stdlib `http.server`) |
| `doctor.py` | CLI (`audit` / `fix` / `serve`) |
| `checks.py` | audit checks + redactor |
| `fixes.py` | branch-only fix applier |
| `ai.py` | optional AI explanations (off by default) |
| `web/index.html` | single-page dashboard UI |
| `tests/test_doctor.py` | test suite |
| `tests/fixtures/make_fixture.py` | planted-issue fixture builder (fake secrets only) |
| `install.sh` / `stop.sh` | bash + Termux launcher |
| `install.ps1` / `stop.ps1` | PowerShell launcher |
| `.env.example` | configuration template |

## Licence

MIT — see [LICENSE](LICENSE).
