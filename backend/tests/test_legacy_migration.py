from scripts.migrate_legacy_ownership import (
    resolve_document_organization,
    resolve_effective_owner,
    resolve_folder_organizations,
)


def test_document_organization_prefers_owner_membership():
    assert (
        resolve_document_organization(
            "user-1",
            {"user-1": "org-a", "user-2": "org-b"},
            "org-default",
            "org-folder",
        )
        == "org-a"
    )


def test_document_organization_falls_back_to_folder():
    assert (
        resolve_document_organization(
            "legacy-owner",
            {},
            "org-default",
            "org-folder",
        )
        == "org-folder"
    )


def test_document_organization_falls_back_to_default():
    assert (
        resolve_document_organization(
            None,
            {},
            "org-default",
        )
        == "org-default"
    )


def test_document_organization_unresolved():
    assert resolve_document_organization("legacy-owner", {}, None) is None


def test_effective_owner_uses_first_known_candidate():
    record = {
        "owner_id": "legacy-owner",
        "uploaded_by": "user-2",
        "created_by": "user-1",
    }

    assert (
        resolve_effective_owner(
            record,
            {"user-1": "org-a", "user-2": "org-b"},
            None,
        )
        == "user-2"
    )


def test_effective_owner_uses_default_for_unknown_owner():
    record = {"owner_id": "legacy-owner"}

    assert (
        resolve_effective_owner(record, {"user-1": "org-a"}, "user-1")
        == "user-1"
    )


def test_effective_owner_preserves_unknown_owner_without_default():
    record = {"owner_id": "legacy-owner"}

    assert resolve_effective_owner(record, {}, None) == "legacy-owner"


def test_folder_organization_prefers_creator_membership():
    folders = [
        {
            "_id": "folder-1",
            "created_by": "user-1",
            "parent_folder_id": "folder-parent",
        }
    ]

    organizations, unresolved = resolve_folder_organizations(
        folders,
        {"user-1": "org-a"},
        "org-default",
    )

    assert organizations == {"folder-1": "org-a"}
    assert unresolved == []


def test_folder_organization_inherits_from_parent():
    folders = [
        {
            "_id": "folder-1",
            "created_by": "legacy-owner",
            "parent_folder_id": "folder-parent",
        },
        {
            "_id": "folder-parent",
            "created_by": "legacy-owner",
            "parent_folder_id": None,
            "organization_id": "org-parent",
        },
    ]

    organizations, unresolved = resolve_folder_organizations(
        folders,
        {},
        None,
    )

    assert organizations == {"folder-parent": "org-parent", "folder-1": "org-parent"}
    assert unresolved == []


def test_folder_organization_resolves_child_before_parent_order():
    folders = [
        {
            "_id": "folder-child",
            "created_by": "legacy-owner",
            "parent_folder_id": "folder-parent",
        },
        {
            "_id": "folder-parent",
            "created_by": "user-1",
            "parent_folder_id": None,
        },
    ]

    organizations, unresolved = resolve_folder_organizations(
        folders,
        {"user-1": "org-a"},
        None,
    )

    assert organizations == {"folder-child": "org-a", "folder-parent": "org-a"}
    assert unresolved == []


def test_folder_organization_falls_back_to_default():
    folders = [
        {
            "_id": "folder-1",
            "created_by": "legacy-owner",
            "parent_folder_id": None,
        }
    ]

    organizations, unresolved = resolve_folder_organizations(
        folders,
        {},
        "org-default",
    )

    assert organizations == {"folder-1": "org-default"}
    assert unresolved == []


def test_folder_organization_unresolved():
    folders = [
        {
            "_id": "folder-1",
            "created_by": "legacy-owner",
            "parent_folder_id": None,
        }
    ]

    organizations, unresolved = resolve_folder_organizations(
        folders,
        {},
        None,
    )

    assert organizations == {}
    assert unresolved == ["folder-1"]
