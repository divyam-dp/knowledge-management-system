import re


EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def validate_email_address(value: str) -> str:
    """Validate an email address.

    Basic syntax is always enforced. Syntactically valid addresses including
    reserved TLDs such as .test (RFC 2606) are accepted so that end-to-end
    testing can use addresses like owner@acme.test.
    """
    value = value.strip().lower()

    if not re.fullmatch(EMAIL_PATTERN, value):
        raise ValueError("Invalid email address")

    return value
