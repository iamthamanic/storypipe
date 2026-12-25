"""Secret redaction applied at write time to every trace/report/bundle string, subprocess argv and env.

Two mechanisms: (1) value patterns (API-key shapes, bearer tokens, private keys, key=value with secret-ish names),
(2) the concrete values of environment variables whose NAMES look secret (KEY, TOKEN, SECRET, PASSWORD, ...).
"""
from __future__ import annotations

import os
import re

MASK = "[REDACTED]"
SECRET_NAME = re.compile(r"(API[_-]?KEY|TOKEN|SECRET|PASSW(OR)?D|CREDENTIAL|AUTH|PRIVATE[_-]?KEY|ACCESS[_-]?KEY|SESSION)", re.I)
PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),                        # OpenAI-style
    re.compile(r"(ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),                  # Slack
    re.compile(r"AKIA[0-9A-Z]{16}"),                               # AWS access key id
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),                         # Google API key
    re.compile(r"hf_[A-Za-z0-9]{30,}"),                            # Hugging Face
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    # key=value with a secret-ish name; not a requirement pin such as "tokenizers==0.23.3" (== / >= / <= / ~= / !=)
    re.compile(r"(?i)\b([A-Za-z0-9_]*(?:api[_-]?key|token|secret|password|passwd)[A-Za-z0-9_]*)\s*(?<![<>=!~])[=:](?!=)\s*([^\s,;\"']{4,})"),
]


def _env_secrets() -> list[str]:
    vals = []
    for k, v in os.environ.items():
        if v and len(v) >= 6 and SECRET_NAME.search(k):
            vals.append(v)
    return sorted(set(vals), key=len, reverse=True)


def redact_text(s: str, env_values: list[str] | None = None) -> str:
    if not s:
        return s
    for v in (env_values if env_values is not None else _env_secrets()):
        s = s.replace(v, MASK)
    for p in PATTERNS[:-1]:
        s = p.sub(MASK, s)
    s = PATTERNS[-1].sub(lambda m: f"{m.group(1)}={MASK}", s)
    return s


def redact(obj, env_values: list[str] | None = None):
    env_values = _env_secrets() if env_values is None else env_values
    if isinstance(obj, str):
        return redact_text(obj, env_values)
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(k, str) and SECRET_NAME.search(k) and isinstance(v, str) and k not in ("voice_id",):
                out[k] = MASK
            else:
                out[k] = redact(v, env_values)
        return out
    if isinstance(obj, (list, tuple)):
        return [redact(v, env_values) for v in obj]
    return obj


def safe_env_names(env: dict | None = None) -> list[str]:
    """Only env var NAMES are ever recorded, never values."""
    return sorted((env or os.environ).keys())
