"""Application-owned interactive OAuth setup; runtime credentials belong to brokers."""

from ._routes import register_oauth_routes

__all__ = [
    "register_oauth_routes",
]
