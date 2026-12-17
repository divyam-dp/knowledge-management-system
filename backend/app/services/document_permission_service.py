
from enum import Enum
from typing import Any


class ResourcePermission(str, Enum):
    READ = "read"
    WRITE = "write"
    EDIT = "edit"
    SHARE = "share"
    DELETE = "delete"
    RESTORE = "restore"


class DocumentPermissionService:
    """
    Permission-aware document and resource authorization.

    Access model:
        RBAC + Resource Ownership + Explicit ACL + ABAC

    Organization isolation is mandatory for every operation.
    """

    ROLE_PERMISSIONS = {
        "admin": {
            ResourcePermission.READ,
            ResourcePermission.WRITE,
            ResourcePermission.EDIT,
            ResourcePermission.SHARE,
            ResourcePermission.DELETE,
            ResourcePermission.RESTORE,
        },
        "member": {
            ResourcePermission.READ,
            ResourcePermission.WRITE,
            ResourcePermission.EDIT,
        },
        "viewer": {
            ResourcePermission.READ,
        },
    }

    def _get(self, obj: Any, *fields: str) -> Any:
        """Get a value from a dictionary or model object."""
        for field in fields:
            if isinstance(obj, dict):
                value = obj.get(field)
            else:
                value = getattr(obj, field, None)

            if value is not None:
                return value

        return None

    def _deny(self, message: str = "Permission denied.") -> None:
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=message,
        )

    def _not_found(self) -> None:
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resource not found.",
        )

    # --------------------------------------------------
    # 1. ORGANIZATION VALIDATION
    # --------------------------------------------------

    def validate_organization(
        self,
        user_id: str,
        org_id: str,
        membership: Any,
    ) -> str:
        """
        Validate active organization membership.

        Returns the user's organization role.
        """

        if not membership:
            self._deny()

        member_user_id = self._get(
            membership, "user_id", "user"
        )

        member_org_id = self._get(
            membership, "org_id", "organization_id",
            "organization"
        )

        is_active = self._get(
            membership, "is_active", "active"
        )

        if str(member_user_id) != str(user_id):
            self._deny()

        if str(member_org_id) != str(org_id):
            self._deny()

        if is_active is not True:
            self._deny("Active organization membership required.")

        role = self._get(membership, "role")

        if not role:
            self._deny()

        role = str(role).lower()

        if role not in self.ROLE_PERMISSIONS:
            self._deny("Invalid organization role.")

        return role

    # --------------------------------------------------
    # 2. RESOURCE VALIDATION
    # --------------------------------------------------

    def validate_resource(
        self,
        resource: Any,
        org_id: str,
    ) -> None:
        """Ensure resource belongs to the requested organization."""

        if not resource:
            self._not_found()

        resource_org_id = self._get(
            resource, "org_id", "organization_id"
        )

        if (
            resource_org_id is None
            or str(resource_org_id) != str(org_id)
        ):
            self._not_found()

    # --------------------------------------------------
    # 3. OWNERSHIP
    # --------------------------------------------------

    def is_owner(
        self,
        user_id: str,
        resource: Any,
    ) -> bool:
        """Check resource creator/owner."""

        owner_id = self._get(
            resource,
            "owner_id",
            "created_by",
            "uploaded_by",
        )

        return (
            owner_id is not None
            and str(owner_id) == str(user_id)
        )

    # --------------------------------------------------
    # 4. EXPLICIT ACL
    # --------------------------------------------------

    def has_explicit_read_access(
        self,
        user_id: str,
        role: str,
        resource: Any,
    ) -> bool:
        """
        Check explicit document read grants.

        Supported ACL examples:

        {
            "users": ["user_id_1"],
            "roles": ["viewer"]
        }

        OR

        [
            {"user_id": "user_id_1", "permission": "read"},
            {"role": "viewer", "permission": "read"}
        ]
        """

        acl = self._get(resource, "doc_acl", "acl")

        if not acl:
            return False

        if isinstance(acl, dict):
            user_grants = acl.get("users", [])
            role_grants = acl.get("roles", [])

            if isinstance(user_grants, dict):
                user_grants = [
                    {
                        "user_id": key,
                        "permissions": value,
                    }
                    for key, value in user_grants.items()
                ]

            if isinstance(role_grants, dict):
                role_grants = [
                    {
                        "role": key,
                        "permissions": value,
                    }
                    for key, value in role_grants.items()
                ]

            acl = [
                *user_grants,
                *role_grants,
            ]

        if not isinstance(acl, list):
            return False

        for grant in acl:
            if not isinstance(grant, dict):
                continue

            permissions = grant.get(
                "permissions",
                grant.get("permission", []),
            )

            if isinstance(permissions, str):
                permissions = [permissions]

            if not isinstance(permissions, (list, tuple, set)):
                continue

            if "read" not in permissions:
                continue

            grant_user = grant.get("user_id")
            grant_role = grant.get("role")

            if (
                grant_user is not None
                and str(grant_user) == str(user_id)
            ):
                return True

            if (
                grant_role is not None
                and str(grant_role).lower() == role
            ):
                return True

        return False

    # --------------------------------------------------
    # 5. FOLDER / ABAC VALIDATION
    # --------------------------------------------------

    def validate_folder_access(
        self,
        resource: Any,
        allowed_folder_ids: set | None = None,
    ) -> bool:
        """
        Validate folder hierarchy constraints.

        allowed_folder_ids represents folder IDs the user
        is permitted to access, including applicable ancestors.

        None means no additional folder restriction was
        supplied by the caller.
        """

        if allowed_folder_ids is None:
            return True

        folder_id = self._get(
            resource, "folder_id"
        )

        ancestors = self._get(
            resource, "folder_ancestors", "ancestors"
        ) or []

        if folder_id is None:
            return False

        allowed_ids = {
            str(folder_id)
        }

        allowed_ids.update(
            str(folder) for folder in ancestors
        )

        return bool(
            allowed_ids.intersection(
                str(folder)
                for folder in allowed_folder_ids
            )
        )

    # --------------------------------------------------
    # 6. DELETION STATE
    # --------------------------------------------------

    def validate_deletion_state(
        self,
        resource: Any,
        action: ResourcePermission,
        role: str,
        is_owner: bool,
    ) -> None:
        """Enforce soft-delete and restore rules."""

        is_deleted = self._get(
            resource, "is_deleted"
        )

        is_deleted = is_deleted is True

        if is_deleted:
            if (
                action == ResourcePermission.RESTORE
                and (role == "admin" or is_owner)
            ):
                return

            self._not_found()

        if action == ResourcePermission.RESTORE:
            self._deny("Resource is not deleted.")

    # --------------------------------------------------
    # 7. MAIN PERMISSION CHECK
    # --------------------------------------------------

    def check_permission(
        self,
        user_id: str,
        org_id: str,
        resource: Any,
        membership: Any,
        action: ResourcePermission,
        allowed_folder_ids: set | None = None,
    ) -> bool:
        """
        Central authorization entry point.

        Order:
        1. Validate organization membership.
        2. Validate resource organization.
        3. Resolve ownership.
        4. Validate deletion state.
        5. Validate folder constraints.
        6. Resolve RBAC / ownership / ACL.
        """

        # 1. Organization membership
        role = self.validate_organization(
            user_id=user_id,
            org_id=org_id,
            membership=membership,
        )

        # 2. Resource organization isolation
        self.validate_resource(
            resource=resource,
            org_id=org_id,
        )

        # 3. Normalize action
        if not isinstance(action, ResourcePermission):
            try:
                action = ResourcePermission(action)
            except (ValueError, TypeError):
                self._deny("Invalid permission action.")

        # 4. Ownership
        owner = self.is_owner(
            user_id=user_id,
            resource=resource,
        )

        # 5. Soft deletion
        self.validate_deletion_state(
            resource=resource,
            action=action,
            role=role,
            is_owner=owner,
        )

        # 6. Folder constraints
        if not self.validate_folder_access(
            resource=resource,
            allowed_folder_ids=allowed_folder_ids,
        ):
            self._deny("Folder access denied.")

        # 7. Ownership permissions
        if owner:
            return True

        # 8. Admin permissions
        if role == "admin":
            return True

        # 9. Explicit read grants
        if action == ResourcePermission.READ:
            if self.has_explicit_read_access(
                user_id=user_id,
                role=role,
                resource=resource,
            ):
                return True

        # 10. Standard RBAC
        allowed_permissions = self.ROLE_PERMISSIONS.get(
            role, set()
        )

        if action in allowed_permissions:
            return True

        self._deny()

    # --------------------------------------------------
    # 8. CONVENIENCE METHODS
    # --------------------------------------------------

    def can_read(self, **kwargs) -> bool:
        return self.check_permission(
            **kwargs,
            action=ResourcePermission.READ,
        )

    def can_write(self, **kwargs) -> bool:
        return self.check_permission(
            **kwargs,
            action=ResourcePermission.WRITE,
        )

    def can_edit(self, **kwargs) -> bool:
        return self.check_permission(
            **kwargs,
            action=ResourcePermission.EDIT,
        )

    def can_share(self, **kwargs) -> bool:
        return self.check_permission(
            **kwargs,
            action=ResourcePermission.SHARE,
        )

    def can_delete(self, **kwargs) -> bool:
        return self.check_permission(
            **kwargs,
            action=ResourcePermission.DELETE,
        )

    def can_restore(self, **kwargs) -> bool:
        return self.check_permission(
            **kwargs,
            action=ResourcePermission.RESTORE,
        )
