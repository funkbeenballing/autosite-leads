"""Local web app: a stdlib HTTP server plus a static single-page frontend."""

from autosite.web.server import make_server, serve

__all__ = ["make_server", "serve"]
