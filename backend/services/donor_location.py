"""The donor's saved location: one point, updated by the app only if the donor agreed to that."""

from __future__ import annotations

from backend.db_services import db_move_donor, db_set_location_updates
from backend.services.errors import ConflictError, NotFoundError


async def set_updates(phone: str, agreed: bool) -> None:
    if not await db_set_location_updates(phone, agreed):
        raise NotFoundError("Complete your donor profile first")


async def move(phone: str, lat: float, lng: float) -> None:
    if not await db_move_donor(phone, lat, lng):
        raise ConflictError("Turn on location updates in your profile first")
