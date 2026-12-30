# ADR 0066: Require a local API token, paste it once in the browser

Status: Accepted (2026-12-29)

## Context
The API accepted loopback clients only, and checked the `Host` and `Origin` headers. It had no
authentication. Any local process could call it, including one run by another account on the same Mac,
and download a full backup. A page on another localhost port passed the origin check. The Dec 23 gap
report called this the top security gap after the MCP server's access.

## Decision
- A random token (256 bits) is created once in the data folder as `api-token`, mode 0600. It is kept
  across restarts (`backend/api_token.py`). Every `/api` and `/v1` request needs it, except
  `GET` and `POST /api/session` (`backend/middleware.py`, `OPEN_API_PATHS`). A missing or wrong token
  gets `401`.
- The token is sent as `Authorization: Bearer`, or as the HttpOnly, SameSite=Strict cookie `stt_token`.
  A browser pastes the token once (`POST /api/session`) and then holds the cookie, so `<a download>`
  links work (`/api/backup`, batch exports) without JavaScript.
- The CLI, MCP server and folder watcher read the file directly (they run as the same user). They use
  `STT_STUDIO_TOKEN` if it is set (`scripts/stt_cli.py`, `api_token()`).
- Settings shows the token on request (`GET /api/session/token`, needs the token). `scripts/dev.sh`
  prints the token once the engine is ready.
- The web app shows a token gate and nothing else until the token is pasted
  (`frontend/src/components/TokenGate.tsx`). A `401` from any local API call opens the gate.
- Rotation is manual: stop the engine, delete `api-token`, start again. Every browser and script then
  needs the new token. No rotation endpoint, to keep the surface small.

## Consequences
- Other local accounts cannot use the API without reading the owner-only file. A process that runs as
  the user can still read it, as it can read the data folder. The token does not protect against
  code running as the same user.
- Browsers hold the token in a cookie. Clearing site data signs a browser out.
- Tests: the test client gets the cookie in `backend/tests/conftest.py`, so the existing tests exercise
  the API as an authorised browser. `backend/tests/test_api_token.py` clears it to check the refusals.
- Not covered: the web page itself, the static files, is served without the token. It holds no data.
- Document: `skills/stt-studio/API_REFERENCE.md` (intro and the three session routes).

## Alternatives considered
- Serve the token inside the page: rejected. Any local process could load the page and read it.
- Token only in the file, no browser login: rejected. The web app would have no way to read it.

Later: ADR 0084 refuses writes from another local port.
