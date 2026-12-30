"""The donor's location: the saved point used for matching, and live sharing during a trip."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from backend.api.auth import get_current_donor
from backend.api.websockets import manager
from backend.services import donor_location, trip_sharing
from backend.services.rate_limit import Limiter, enforce

router = APIRouter(prefix="/api/donor", tags=["donor location"])

# The app sends a position about every 30 seconds, and its saved location once per opening.
_position_reports = Limiter("trip_position", max_events=12, window_seconds=60)
_location_updates = Limiter("donor_location", max_events=30, window_seconds=3600)


class Position(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class LocationUpdates(BaseModel):
    agreed: bool


class Sharing(BaseModel):
    sharing: bool


@router.post("/location/updates")
async def set_location_updates(payload: LocationUpdates, donor_phone: str = Depends(get_current_donor)):
    """Agree to (or stop) the app updating the saved location whenever the donor opens it."""
    await donor_location.set_updates(donor_phone, payload.agreed)
    return {"status": "ok", "location_updates": payload.agreed}


@router.post("/location")
async def update_location(payload: Position, donor_phone: str = Depends(get_current_donor)):
    """Replace the saved location. Refused unless the donor agreed to updates."""
    await enforce(_location_updates, donor_phone, "Your location was updated many times already. Try again later.")
    await donor_location.move(donor_phone, payload.lat, payload.lng)
    return {"status": "ok"}


@router.get("/trips")
async def get_trips(donor_phone: str = Depends(get_current_donor)):
    """Requests this donor said yes to, so a yes given on the phone also shows up in the app."""
    return {"trips": await trip_sharing.current_trips(donor_phone)}


@router.post("/trips/{dispatch_id}/sharing")
async def set_trip_sharing(dispatch_id: str, payload: Sharing, donor_phone: str = Depends(get_current_donor)):
    """Start or stop showing the hospital where the donor is. Off until the donor turns it on for this trip."""
    await trip_sharing.set_sharing(donor_phone, dispatch_id, payload.sharing, manager.broadcast_raw)
    return {"status": "ok", "sharing": payload.sharing}


@router.post("/trips/{dispatch_id}/position")
async def report_trip_position(dispatch_id: str, payload: Position, donor_phone: str = Depends(get_current_donor)):
    """One position during the trip. `sharing: false` in the answer tells the app to stop."""
    await enforce(_position_reports, donor_phone, "Too many position updates")
    return await trip_sharing.report_position(donor_phone, dispatch_id, payload.lat, payload.lng, manager.broadcast_raw)
