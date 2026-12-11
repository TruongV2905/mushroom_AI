"""Collect all routers; make new endpoints visible by including their routers here."""
from fastapi import APIRouter

from app.routers import analysis, health, mushrooms

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(mushrooms.router)
api_router.include_router(analysis.router)
