"""Registers the platform API's routers. Import ``api`` from here so every router is attached."""

from .core import api
from .routers import access, backups, billing, clubs, entitlements, jobs, push, reference, release_notes, stats, switches, users

api.add_router("", access.router)
api.add_router("", clubs.router)
api.add_router("", backups.router)
api.add_router("", entitlements.router)
api.add_router("", jobs.router)
api.add_router("", reference.router)
api.add_router("", switches.router)
api.add_router("", billing.router)
api.add_router("", stats.router)
api.add_router("", users.router)
api.add_router("", push.router)
api.add_router("", release_notes.router)

__all__ = ["api"]
