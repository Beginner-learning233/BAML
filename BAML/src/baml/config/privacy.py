"""Conservative guard for common credential flags. Logs never accept free text."""
import re

_PRIVATE = re.compile(
    r"(?i)(?:^|[\s?&;/\-])(?:pass(?:word|wd)?|pwd|(?:access|refresh|auth|id)?[-_]?token|"
    r"(?:api|private|access|client)?[-_]?key|(?:client[-_]?)?secret|authorization|cookie|"
    r"密码|令牌|密钥)(?=[\s=:]|$)|\bbearer\s+|://[^/\s]+:[^/\s]+@|"
    r"(?:\bsk-[\w-]{12,}|\bgh[pousr]_\w{12,}|\beyJ[\w-]+\.[\w-]+\.[\w-]+)"
)


def sensitive(text):
    return bool(_PRIVATE.search(text.replace('"', "").replace("'", "")))
