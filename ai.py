"""Optional AI explanations per finding type (off by default).

Only active when OPENAI_API_KEY is set (any OpenAI-compatible provider via
OPENAI_BASE_URL / OPENAI_MODEL). Findings never contain secret values, and
everything sent is passed through redact() first. Any failure degrades
gracefully: explanations are simply omitted and noted in the report meta.
"""

import json
import os
import urllib.request

from checks import redact


def ai_enabled():
    return bool(os.environ.get("OPENAI_API_KEY"))


def explain_findings(report):
    """Attach `ai_explanation` to findings, one call per unique pattern type.

    Returns (report, note). Mutates a copy-safe way: findings get a new key.
    """
    if not ai_enabled():
        return report, "AI explanations off (no OPENAI_API_KEY set)"
    key = os.environ["OPENAI_API_KEY"]
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    types = sorted({f["pattern_type"] for f in report["findings"]})
    explanations = {}
    for ptype in types:
        prompt = redact(
            "In 1-2 plain sentences, explain why this code-audit finding "
            f"matters and how to fix it: pattern type '{ptype}'. "
            "Do not ask for or invent any secret values.")
        payload = json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 120,
        }).encode()
        req = urllib.request.Request(
            base + "/chat/completions", data=payload, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + key})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
            explanations[ptype] = data["choices"][0]["message"]["content"].strip()
        except Exception:
            return report, ("AI explanations unavailable (provider error) — "
                            "audit results are unaffected")
    for f in report["findings"]:
        if f["pattern_type"] in explanations:
            f["ai_explanation"] = explanations[f["pattern_type"]]
    return report, f"AI explanations added by {model} (labelled per finding)"
