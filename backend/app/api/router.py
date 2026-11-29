"""
DevPilot AI - Primary API Router Aggregator.

Only /auth is public. Every other router is mounted behind `get_current_user`,
so any route added to them requires a valid access token by default.
"""

from fastapi import APIRouter, Depends
from .dependencies import get_current_user
from .routes import auth, projects, specs

api_router = APIRouter()

# Public
api_router.include_router(auth.router)

# Authenticated
_protected = [Depends(get_current_user)]
api_router.include_router(projects.router, dependencies=_protected)
api_router.include_router(specs.router, dependencies=_protected)
