# Credential rotation

Rotate compromised credentials at the provider first, then update the matching
deployment secret. Do not put credential values in this document, source
control, issue comments, or chat.

## MongoDB Atlas

1. In Atlas, open **Database Access**, select the application database user,
   and change its password. If the account is compromised, revoke or disable
   the old credential after the replacement is ready.
2. Update `MONGODB_URI` in the deployment platform's secret manager. URL-encode
   reserved characters in the password (for example, use a placeholder such as
   `<URL_ENCODED_PASSWORD>` in a connection-string template).
3. Restart or redeploy the backend so it reads the new secret.
4. Check backend startup/health logs for a successful database connection and
   verify an authenticated database-backed request. Do not put the URI in logs.

## Groq

1. Revoke the old key in the Groq Console.
2. Create a replacement key.
3. Update the deployment secret `GROQ_API_KEY` and redeploy.
4. Confirm an authorized backend AI request succeeds, then confirm the old key
   is revoked in the provider console.

## JWT signing secret

Generate a new secret locally:

```sh
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Update the deployment secret `JWT_SECRET_KEY` and redeploy. Changing this
secret invalidates every existing access and onboarding token; users must sign
in again. Do not copy the generated value into this document or source control.

## Completion checklist

- [ ] Old MongoDB password is revoked/rotated at Atlas.
- [ ] Old Groq key is revoked.
- [ ] JWT secret was replaced; users were told to sign in again.
- [ ] Backend restarted and provider connectivity checked without exposing
      credential values.
- [ ] `git ls-files backend/.env` returns no output.
- [ ] Reviewed the change diff for accidental credentials before publishing.
