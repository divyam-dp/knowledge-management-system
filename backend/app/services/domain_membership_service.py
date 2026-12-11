import re
from datetime import datetime, timezone
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from app.db.mongodb import get_database
from app.schemas.organizations import (
    MembershipStatus,
    OrgRole,
    OrgStatus,
    normalize_email_domain,
)

PERSONAL_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "msn.com",
    "yahoo.com",
    "yahoo.co.in",
    "ymail.com",
    "aol.com",
    "icloud.com",
    "me.com",
    "mac.com",
    "proton.me",
    "protonmail.com",
    "gmx.com",
    "zoho.com",
    "yandex.com",
    "mail.com",
}

USERS_COLLECTION = "users"
ORGANIZATIONS_COLLECTION = "organizations"
MEMBERS_COLLECTION = "organization_members"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def resolve_verified_org_for_email(email: str) -> dict | None:
    """
    Resolve a uniquely verified organization for an email domain.

    This only returns an organization when the system has a reliable
    verification signal (`domain_verified` is true). Missing/false values
    are treated as unverified.
    """

    domain = normalize_email_domain(email)

    if not domain or domain in PERSONAL_EMAIL_DOMAINS:
        return None

    db = get_database()
    organizations = db[ORGANIZATIONS_COLLECTION]

    matches = await organizations.find(
        {
            "domain": {
                "$regex": f"^{re.escape(domain)}$",
                "$options": "i",
            },
            "domain_verified": True,
            "status": OrgStatus.ACTIVE.value,
        },
        {"_id": 1, "name": 1, "status": 1, "domain": 1},
    ).to_list(length=3)

    # Ambiguous or duplicate domain mappings are unsafe for auto-assignment.
    if len(matches) != 1:
        return None

    return matches[0]


async def auto_assign_membership_by_verified_domain(
    user: dict,
) -> dict | None:
    """
    Auto-create an active MEMBER membership when the user's email domain
    maps to a single verified active organization.

    Revoked/removed historical memberships are not reactivated automatically.
    """

    db = get_database()

    users = db[USERS_COLLECTION]
    memberships = db[MEMBERS_COLLECTION]
    organizations = db[ORGANIZATIONS_COLLECTION]

    user_id = user.get("_id") or user.get("id")
    email = user.get("email")

    if not user_id or not email:
        return None

    current_user = await users.find_one({"_id": user_id})

    if current_user is None:
        return None

    if current_user.get("status") != "active":
        return None

    # Respect existing active membership (idempotent login/signup).
    existing_active = await memberships.find_one(
        {
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if existing_active:
        organization = await organizations.find_one(
            {"_id": existing_active["organization_id"]}
        )

        if (
            organization is None
            or organization.get("status") != OrgStatus.ACTIVE.value
        ):
            return None

        if (
            current_user.get("parent_organization_id")
            != organization["_id"]
        ):
            await users.update_one(
                {"_id": user_id},
                {
                    "$set": {
                        "parent_organization_id": organization["_id"],
                        "updated_at": _utc_now(),
                    }
                },
            )
            current_user = (
                await users.find_one({"_id": user_id})
                or current_user
            )

        return {
            "membership": existing_active,
            "organization": organization,
            "user": current_user,
        }

    organization = await resolve_verified_org_for_email(email)

    if organization is None:
        return None

    # Do not auto-reactivate revoked/removed/inactive historical memberships.
    existing_org_membership = await memberships.find_one(
        {
            "user_id": user_id,
            "organization_id": organization["_id"],
        }
    )

    if existing_org_membership is not None:
        return None

    # Do not overwrite an existing org assignment (e.g. revoked flow).
    if current_user.get("parent_organization_id"):
        return None

    now = _utc_now()
    membership = {
        "_id": str(uuid4()),
        "user_id": user_id,
        "organization_id": organization["_id"],
        "employee_id": None,
        "role": OrgRole.MEMBER.value,
        "status": MembershipStatus.ACTIVE.value,
        "joined_at": now,
        "left_at": None,
        "created_at": now,
        "updated_at": now,
    }

    # Assign parent org first only when it is currently unset.
    user_update = await users.update_one(
        {
            "_id": user_id,
            "parent_organization_id": None,
            "status": "active",
        },
        {
            "$set": {
                "parent_organization_id": organization["_id"],
                "updated_at": now,
            }
        },
    )

    if user_update.modified_count != 1:
        latest_user = await users.find_one({"_id": user_id})
        latest_active = await memberships.find_one(
            {
                "user_id": user_id,
                "status": MembershipStatus.ACTIVE.value,
            }
        )

        if latest_active and latest_user:
            latest_org = await organizations.find_one(
                {"_id": latest_active["organization_id"]}
            )

            if latest_org and latest_org.get("status") == OrgStatus.ACTIVE.value:
                return {
                    "membership": latest_active,
                    "organization": latest_org,
                    "user": latest_user,
                }

        return None

    try:
        await memberships.insert_one(membership)
    except DuplicateKeyError:
        await users.update_one(
            {
                "_id": user_id,
                "parent_organization_id": organization["_id"],
            },
            {
                "$set": {
                    "parent_organization_id": None,
                    "updated_at": _utc_now(),
                }
            },
        )

        latest_active = await memberships.find_one(
            {
                "user_id": user_id,
                "status": MembershipStatus.ACTIVE.value,
            }
        )

        if latest_active:
            latest_org = await organizations.find_one(
                {"_id": latest_active["organization_id"]}
            )
            latest_user = await users.find_one({"_id": user_id})

            if latest_org and latest_user and latest_org.get("status") == OrgStatus.ACTIVE.value:
                return {
                    "membership": latest_active,
                    "organization": latest_org,
                    "user": latest_user,
                }

        return None

    refreshed_user = await users.find_one({"_id": user_id})

    return {
        "membership": membership,
        "organization": organization,
        "user": refreshed_user or current_user,
    }
