"""Pattern-based masking for the local dashboard projection."""
import re

SECRET_KEY = re.compile(
    r"^(?:authorization|proxy-authorization|cookie|set-cookie|"
    r".*(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|"
    r"client[_-]?secret|private[_-]?key|credential).*)$", re.I
)
TEXT_PATTERNS = [
    re.compile(r"\b(?:sk-[\w-]{12,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[\w]{20,}|"
               r"xox[baprs]-[\w-]+|(?:AKIA|ASIA)[A-Z0-9]{16})\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
]
ASSIGNMENT = re.compile(
    r"""(?i)(?<![\w-])(["']?[\w-]*(?:api[_-]?key|password|passwd|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret[_-]?key)["']?\s*[:=]\s*)(?:"[^"\n]*"|'[^'\n]*'|[^\s&;,}]+)"""
)


def mask(value):
    if isinstance(value, dict):
        return {key: "[REDACTED]" if SECRET_KEY.fullmatch(key) else mask(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [mask(item) for item in value]
    if isinstance(value, str):
        for pattern in TEXT_PATTERNS:
            value = pattern.sub("[REDACTED]", value)
        return ASSIGNMENT.sub(r"\1[REDACTED]", value)
    return value
