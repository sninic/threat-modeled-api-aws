import re

SENSITIVE_PATTERNS = {
    "SSN": r"(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}",
    "CREDIT_CARD": r"\b(?:\d{4}[- ]?){3}\d{4}\b|\b((?:\d{4}[- ]?)(?:\d{6}[- ]?)\d{5})\b",
    "EMAIL": r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b",
    "SECRET_KEY": r"(?i)\b(?:password|secret|api_key)\s*[:=]\s*['\"][A-Za-z0-9%+\-_= ]{8,50}['\"]",
    "PHONE": r"(?:^|(?<=\W))\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b",
    "ADDRESS": r"\b\d{1,5}\s+[A-Za-z0-9\s.]+?,\s*[A-Za-z\s]+,\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?\b",
    "SCRIPT": r"(</?script>)|(javascript:)"
}

def redact(text: str) -> str:
    redacted = text
    
    for name,pattern in SENSITIVE_PATTERNS.items():
        redacted = re.sub(pattern, f"{name}_REDACTED", redacted)
        
    return redacted
