"""Enrutador principal de la versión 1 del API (`/api/v1`)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.endpoints import admin, analytics, auth, transactions
from app.api.v1.endpoints.transactions import get_evidence_image

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(admin.router)
api_v1_router.include_router(transactions.router)
api_v1_router.include_router(analytics.router)
api_v1_router.add_api_route(
    "/evidence/{file_path:path}",
    get_evidence_image,
    methods=["GET"],
    tags=["Evidencias S3"],
)
