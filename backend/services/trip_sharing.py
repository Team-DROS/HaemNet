"""A donor's live position on the way to the hospital.

It exists only while all of this holds: the donor said yes, they turned sharing on for this trip,
the request is open, and they have not arrived. Only the latest position is kept, and it deletes
itself if the phone goes quiet.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.db_services import db_set_live_position, db_set_live_sharing, db_trips_for_donor
from backend.dispatch_store import dispatch_store
from backend.services.donor_map import TRAVELLING
from backend.services.errors import ConflictError, NotFoundError
from backend.services.geo import haversine_km, travel_minutes
from backend.services.phone import phone_variants

# Close enough to count as arrived. The hospital's point is its geocoded address, so allow for a campus.
ARRIVED_KM = 0.2
# A trip within 10 km takes far less. Past this the donor most likely forgot to stop.
LONGEST_SHARE = timedelta(hours=3)

NotifyRaw = Callable[[str, dict[str, Any]], Awaitable[None]]


async def _own_entry(phone: str, dispatch_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The request and this donor's place in it. Raises NotFoundError unless they were matched to it."""
    dispatch = await dispatch_store.get_dispatch(dispatch_id)
    variants = set(phone_variants(phone))
    for entry in ((dispatch or {}).get("donors") or {}).values():
        if dispatch and entry.get("phone") in variants:
            return dispatch, entry
    raise NotFoundError("You were not matched to this request")


def _on_the_way(dispatch: dict[str, Any], entry: dict[str, Any]) -> bool:
    return not dispatch.get("is_complete") and entry.get("status") in TRAVELLING


async def current_trips(phone: str) -> list[dict[str, Any]]:
    """Open requests this donor has said yes to, in the app or on the phone, newest first."""
    return await db_trips_for_donor(phone)


async def set_sharing(phone: str, dispatch_id: str, sharing: bool, notify: NotifyRaw) -> None:
    """Start or stop sharing. Stopping always works, even after the trip is over."""
    dispatch, entry = await _own_entry(phone, dispatch_id)
    if sharing and not _on_the_way(dispatch, entry):
        raise ConflictError("This trip has ended")
    await db_set_live_sharing(dispatch_id, entry["donor_id"], sharing)
    if not sharing:
        await notify(dispatch_id, {"type": "donor_location_stopped", "donor_id": entry["donor_id"]})


async def report_position(phone: str, dispatch_id: str, lat: float, lng: float, notify: NotifyRaw) -> dict[str, Any]:
    """Take one position from the donor's phone. The answer tells the app whether to keep sending."""
    dispatch, entry = await _own_entry(phone, dispatch_id)
    donor_id = entry["donor_id"]
    if not entry.get("live_since"):
        return {"sharing": False, "reason": "off"}
    since = datetime.fromisoformat(entry["live_since"])
    km = haversine_km(dispatch.get("lat") or 0.0, dispatch.get("lng") or 0.0, lat, lng)

    reason = None
    if not _on_the_way(dispatch, entry):
        reason = "ended"
    elif datetime.now(timezone.utc) - since > LONGEST_SHARE:
        reason = "expired"
    elif km <= ARRIVED_KM:
        reason = "arrived"
    if reason:
        await db_set_live_sharing(dispatch_id, donor_id, False)
        event = "donor_arrived" if reason == "arrived" else "donor_location_stopped"
        await notify(dispatch_id, {"type": event, "donor_id": donor_id})
        return {"sharing": False, "reason": reason}

    await db_set_live_position(dispatch_id, donor_id, lat, lng)
    await notify(
        dispatch_id,
        {
            "type": "donor_location",
            "donor_id": donor_id,
            "lat": lat,
            "lng": lng,
            "distance_km": round(km, 1),
            "eta_minutes": travel_minutes(km),
        },
    )
    return {"sharing": True, "reason": None}
