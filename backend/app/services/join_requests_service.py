from datetime import datetime, timezone

from app.db.mongodb import get_database
from app.repositories.organizations_join_request_repository import (
    create_join_request,
    get_join_request,
    list_join_requests_by_user,
    list_join_requests_by_organization,
    update_join_request_status,
)
from app.repositories.organizations_member_repository import (
    create_membership,
    get_active_membership_by_user,
    get_membership,
    reactivate_membership,
)
from app.schemas.organizations import (
    JoinRequestStatus,
    MembershipStatus,
    OrgRole,
)

USERS_COLLECTION = "users"
MEMBERS_COLLECTION = "organization_members"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def submit_join_request(
    organization_id: str,
    user_id: str,
    message: str | None = None,
) -> dict:
    existing_membership = await get_membership(
        organization_id=organization_id,
        user_id=user_id,
    )

    if (
        existing_membership is not None
        and existing_membership.get("status")
        == MembershipStatus.ACTIVE.value
    ):
        raise ValueError(
            "You are already a member of this organization."
        )

    return await create_join_request(
        organization_id=organization_id,
        user_id=user_id,
        message=message,
    )


async def get_organization_join_requests(
    organization_id: str,
    status: JoinRequestStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    requests = await list_join_requests_by_organization(
        organization_id=organization_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    if not requests:
        return []

    user_ids = list({request["user_id"] for request in requests})
    users = await get_database()["users"].find(
        {"_id": {"$in": user_ids}},
        {"_id": 1, "email": 1, "full_name": 1},
    ).to_list(length=len(user_ids))
    users_by_id = {user["_id"]: user for user in users}

    for request in requests:
        requester = users_by_id.get(request["user_id"], {})
        request["user_email"] = requester.get("email")
        request["user_full_name"] = requester.get("full_name")

    return requests


async def get_user_join_requests(user_id: str) -> list[dict]:
    """Retrieve the authenticated user's request history with organization names."""

    requests = await list_join_requests_by_user(user_id)
    if not requests:
        return []

    organization_ids = list(
        {request["organization_id"] for request in requests}
    )
    organizations = await get_database()["organizations"].find(
        {"_id": {"$in": organization_ids}},
        {"_id": 1, "name": 1},
    ).to_list(length=len(organization_ids))
    names = {
        organization["_id"]: organization.get("name")
        for organization in organizations
    }

    for request in requests:
        request["organization_name"] = names.get(
            request["organization_id"],
            "Unavailable organization",
        )

    return requests


async def review_join_request(
    organization_id: str,
    request_id: str,
    decision: JoinRequestStatus,
    reviewer_id: str,
) -> dict:
    if decision == JoinRequestStatus.PENDING:
        raise ValueError("Decision must be approved or rejected.")

    join_request = await get_join_request(
        organization_id=organization_id,
        request_id=request_id,
    )

    if join_request is None:
        raise ValueError("Join request not found.")

    if (
        join_request.get("status")
        != JoinRequestStatus.PENDING.value
    ):
        raise ValueError("Join request has already been processed.")

    reviewer_membership = await get_membership(
        organization_id=organization_id,
        user_id=reviewer_id,
    )

    if (
        reviewer_membership is None
        or reviewer_membership.get("status")
        != MembershipStatus.ACTIVE.value
        or reviewer_membership.get("role")
        not in {OrgRole.OWNER.value, OrgRole.ADMIN.value}
    ):
        raise ValueError(
            "You are not authorized to process this join request."
        )

    if decision == JoinRequestStatus.REJECTED:
        updated_request = await update_join_request_status(
            organization_id=organization_id,
            request_id=request_id,
            status=JoinRequestStatus.REJECTED,
            reviewer_id=reviewer_id,
        )

        if updated_request is None:
            raise ValueError(
                "Join request has already been processed."
            )

        return {
            "request": updated_request,
            "membership": None,
        }

    requester_id = join_request["user_id"]

    active_membership = await get_active_membership_by_user(
        requester_id
    )

    if active_membership is not None:
        raise ValueError(
            "User already has an active organization membership."
        )

    db = get_database()

    users = db[USERS_COLLECTION]

    requester = await users.find_one({"_id": requester_id})

    if requester is None:
        raise ValueError("Requesting user no longer exists.")

    previous_parent_organization_id = requester.get(
        "parent_organization_id"
    )

    now = _utc_now()

    await users.update_one(
        {"_id": requester_id},
        {
            "$set": {
                "parent_organization_id": organization_id,
                "updated_at": now,
            }
        },
    )

    try:
        existing_membership = await get_membership(
            organization_id=organization_id,
            user_id=requester_id,
        )

        if existing_membership is not None:
            # Explicit admin approval may restore a previously revoked
            # membership; automatic login/domain matching never does.
            membership = await reactivate_membership(
                user_id=requester_id,
                organization_id=organization_id,
                role=OrgRole.MEMBER,
            )
        else:
            membership = await create_membership(
                user_id=requester_id,
                organization_id=organization_id,
                role=OrgRole.MEMBER,
            )
    except Exception:
        if previous_parent_organization_id is None:
            await users.update_one(
                {"_id": requester_id},
                {
                    "$set": {
                        "parent_organization_id": None,
                        "updated_at": _utc_now(),
                    }
                },
            )
        raise

    try:
        updated_request = await update_join_request_status(
            organization_id=organization_id,
            request_id=request_id,
            status=JoinRequestStatus.APPROVED,
            reviewer_id=reviewer_id,
        )

        if updated_request is None:
            raise ValueError(
                "Join request has already been processed."
            )

    except Exception:
        await db[MEMBERS_COLLECTION].update_one(
            {"_id": membership["id"]},
            {
                "$set": {
                    "status": MembershipStatus.REMOVED.value,
                    "updated_at": _utc_now(),
                }
            },
        )

        if previous_parent_organization_id is None:
            await users.update_one(
                {"_id": requester_id},
                {
                    "$set": {
                        "parent_organization_id": None,
                        "updated_at": _utc_now(),
                    }
                },
            )

        raise

    return {
        "request": updated_request,
        "membership": membership,
    }
