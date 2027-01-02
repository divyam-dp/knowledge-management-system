# “Failed to fetch” investigation (not yet diagnosed)

No frontend or backend changes in this investigation note resolve the reported
browser error. Use the browser Network tab and check one request at a time.

1. **API base URL by environment:** inspect the frontend's configured API base
   URL (typically a `NEXT_PUBLIC_*` setting) in local, preview, and production
   builds. Evidence: the request's **Request URL** points to the expected
   backend host for that environment; a stale localhost URL in a deployed
   browser or a wrong host confirms a configuration cause.
2. **CORS and frontend origin:** compare the request's `Origin` header with
   backend CORS `allow_origins`. Evidence: a failed `OPTIONS` preflight or
   missing `Access-Control-Allow-Origin` / credential headers confirms a CORS
   mismatch. Check the exact scheme, hostname, and port.
3. **API path prefix:** compare the request URL path to the backend router
   prefix, currently `/api/v1`. Evidence: a request missing `/api/v1` (or a
   duplicate prefix) and a corresponding 404 confirms a path-construction bug.
4. **Mixed content:** if the frontend is loaded over HTTPS, check whether the
   API URL uses HTTP. Evidence: the browser console reports a blocked
   mixed-content request and the Network tab shows it blocked before a normal
   HTTP response. Use HTTPS for the API in deployed environments.

Record the failing request URL, method, status (if any), preflight result, and
console message. Redact authorization headers, cookies, tokens, and request
bodies containing personal data before sharing evidence.
