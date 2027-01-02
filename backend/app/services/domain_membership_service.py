"""Membership automation policy.

Automatic joining is disabled until a verified-ownership method exists.
"""


async def auto_assign_membership_by_verified_domain(
    user: dict,
) -> dict | None:
    """Return no match; email-domain-based membership is intentionally off."""

    return None
