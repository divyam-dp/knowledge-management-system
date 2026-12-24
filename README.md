# knowledge-management-system

## Local development

Run the API and document worker as separate processes:

```powershell
.\start-kms.ps1
```

This starts the API on `127.0.0.1:8001` and the standalone document worker
together. Use this startup flow for local development; running Uvicorn directly
starts only the API.

## Organization access and document sharing

Users without an organization can search and request membership from
**Accounts → Organization**. An organization Owner or Admin reviews requests
from **Accounts → Members**; approval assigns the default Member role and the
requester must sign in again.

Organization Owners and Admins can open a document in the workspace and use
**Share** to grant an existing document permission to a registered user's
email. Shares are document-specific and do not add the recipient to the source
organization. Recipients can find active grants in **Shared**. Owners and
Admins can review relevant incoming and outgoing activity and revoke outgoing
grants from **Accounts → Members**.
