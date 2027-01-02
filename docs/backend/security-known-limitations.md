# Backend security limitations

- Automatic joining based on an email domain is disabled. A matching or
  organization-verified domain does not establish that a user controls the
  address. Users must use the existing organization membership request and
  approval flow until a verified-ownership method is selected and implemented.
- Cross-organization member transfers remain blocked with HTTP 403 until
  destination-organization approval is implemented.
- Credential rotation is still required for MongoDB, Groq, and JWT secrets;
  follow `docs/security/credential-rotation.md`.
