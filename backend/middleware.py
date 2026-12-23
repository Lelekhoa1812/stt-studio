"""Loopback-only access and request body limits."""
from __future__ import annotations

import ipaddress
import json
import re
from functools import partial

from fastapi import HTTPException

from backend.history_routes import MAX_RESTORE_BYTES
from backend.live_config import live
from backend.openai_routes import TRANSCRIPTIONS_PATH, TRANSLATIONS_PATH, error_body
from backend.transcript_import import MAX_IMPORT_BYTES


MAX_JSON_BODY_BYTES = 1024 * 1024
MAX_TRANSCRIPT_BODY_BYTES = 4 * 1024 * 1024
# These carry a whole transcript, so they get the larger limit.
TRANSCRIPT_ROUTES = re.compile(r"POST /api/jobs/[^/]+/ai|PUT /api/jobs/[^/]+/segments|POST /api/render")


class LocalAndBoundedUploadMiddleware:
    """Enforce loopback access and cap request bodies before multipart parsing."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    async def _reject(send, status: int, detail: str, openai: bool = False):
        body = json.dumps(error_body(status, detail) if openai else {"detail": detail}).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode("ascii"))]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        reject = partial(self._reject, send, openai=scope.get("path", "").startswith("/v1/"))
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        peer = (scope.get("client") or ("", 0))[0]
        try:
            if not ipaddress.ip_address(peer).is_loopback:
                await reject(403, "This API only accepts local connections")
                return
        except ValueError:
            await reject(403, "This API only accepts local connections")
            return

        from urllib.parse import urlsplit
        try:
            hostname = (urlsplit("//" + headers.get(b"host", b"").decode("latin-1")).hostname or "").lower()
            local_host = hostname == "localhost" or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            local_host = False
        if not local_host:
            await reject(403, "Host must be localhost or a loopback address")
            return

        if scope.get("method") in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = headers.get(b"origin")
            if origin:
                try:
                    origin_host = (urlsplit(origin.decode("latin-1")).hostname or "").lower()
                except ValueError:
                    origin_host = ""
                if origin_host not in {"localhost", "127.0.0.1", "::1"}:
                    await reject(403, "Mutations are only allowed from a local origin")
                    return

        is_upload = (scope.get("method") == "POST" and scope.get("path") in {"/api/jobs", "/api/batches", "/api/probe", "/api/restore", "/api/live", "/api/import",
                                                                          TRANSCRIPTIONS_PATH, TRANSLATIONS_PATH}
                     and headers.get(b"content-type", b"").lower().startswith(b"multipart/form-data"))
        if is_upload:
            total_limit = {"/api/batches": live().MAX_BATCH_UPLOAD_BYTES,
                           "/api/restore": MAX_RESTORE_BYTES, "/api/import": MAX_IMPORT_BYTES}.get(scope.get("path"), live().MAX_UPLOAD_BYTES)
            request_limit = total_limit + live().MAX_MULTIPART_OVERHEAD_BYTES
            label = "Multipart request"
        else:
            # Every other request is small JSON or an empty GET.
            carries_transcript = TRANSCRIPT_ROUTES.fullmatch(f"{scope.get('method')} {scope.get('path')}") is not None
            request_limit = MAX_TRANSCRIPT_BODY_BYTES if carries_transcript else MAX_JSON_BODY_BYTES
            label = "Request body"
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                declared_size = int(declared)
            except ValueError:
                await reject(400, "Invalid Content-Length header")
                return
            if declared_size > request_limit:
                await reject(413, f"{label} exceeds {request_limit} byte limit")
                return
        received = 0

        async def bounded_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > request_limit:
                    raise HTTPException(413, f"{label} exceeds {request_limit} byte limit")
            return message

        await self.app(scope, bounded_receive, send)
