"""
DevPilot AI - Primary API Router Aggregator.

Only /auth is public. Every other router is mounted behind `get_current_user`,
so any route added to them requires a valid access token by default. Reports are the
one exception: they also accept a short-lived, single-report link token (see reports.py).
"""

from fastapi import APIRouter, Depends
from .dependencies import get_current_user
from ..schemas.errors import errors
from .routes import auth, execution, generation, knowledge, projects, reports, specs, workflow

api_router = APIRouter()

# Public
api_router.include_router(auth.router)

# Authenticated (project routers additionally check project ownership)
_protected = [Depends(get_current_user)]
api_router.include_router(projects.router, dependencies=_protected, responses=errors(401))
api_router.include_router(specs.router, dependencies=_protected, responses=errors(401))
api_router.include_router(knowledge.router, dependencies=_protected, responses=errors(401))
api_router.include_router(generation.router, dependencies=_protected, responses=errors(401))
api_router.include_router(workflow.router, dependencies=_protected, responses=errors(401))
api_router.include_router(execution.router, dependencies=_protected, responses=errors(401))

# Bearer token OR single-report link token (authorization enforced inside)
api_router.include_router(reports.router)
