# 0084. Refuse writes sent from another page on this Mac

Date: 2026-12-31

## Status

Accepted. Narrows the Origin rule described in ADR 0066.

## Context

The Origin check accepted any localhost port. Cookies ignore the port, and `SameSite=Strict` counts two ports on
localhost as the same site, so a page served by another local program could send a form POST with the user's token
cookie (restore, import, new job, unload). A probe on 2026-12-31 got 200 for `POST /api/models/unload` with
`Origin: http://localhost:3000` and a valid cookie.

## Decision

For POST, PUT, PATCH and DELETE:

- refuse `Sec-Fetch-Site: same-site` or `cross-site` (browsers set it and pages cannot);
- when the header is absent, require the Origin's host and port to equal the Host header;
- keep requiring a loopback Origin.

Requests with neither header (CLI, MCP, the `openai` client) are unchanged.

## Consequences

The dev server proxy still works in current browsers, which send `same-origin`. A browser without Sec-Fetch-Site
cannot write through the dev proxy, because the port differs; the built app is unaffected.

## Evidence

`backend/tests/test_api.py::test_a_page_on_another_local_port_cannot_change_anything_with_the_browsers_cookie`
failed before the change.
