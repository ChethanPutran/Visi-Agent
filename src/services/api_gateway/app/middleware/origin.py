"""Refuses requests that a web page from somewhere else makes through the owner's browser.

CORS only stops such a page reading the reply; some requests are carried out all the same.
"""
from typing import List
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class OwnPagesOnly:
    def __init__(self, app: ASGIApp, origins: List[str]):
        self.app = app
        self.origins = set(origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            request = Request(scope)
            origin = request.headers.get("origin")
            # A browser names the page a request comes from. The API's own pages, such as /docs, are allowed
            if origin and origin not in self.origins and urlsplit(origin).netloc != request.headers.get("host"):
                await JSONResponse({"detail": "This page may not use the API."}, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
