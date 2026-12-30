"""Calling one donor by hand from the hospital's map.

It is the same automated call as a normal request, for one donor. The donor's own choices and
recovery time always win, a donor who has already answered is never called again, and limits keep
one person from being rung repeatedly.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Optional

from backend.config import settings
from backend.db_services import db_donors_near, get_donor_by_id
from backend.dispatch_store import dispatch_store
from backend.schemas.models import CallStatus, DonorNode, DonorStatusUpdate
from backend.services.blood_groups import request_groups
from backend.services.calling import donor_node_for_call, place_call
from backend.services.donor_availability import callable_now
from backend.services.errors import ConflictError, NotFoundError, ServiceUnavailableError
from backend.services.geo import haversine_km
from backend.services.location_privacy import valid_refs
from backend.services.rate_limit import Limiter, enforce

logger = logging.getLogger(__name__)

Notify = Callable[[str, DonorStatusUpdate], Awaitable[None]]

# How far, and how many donors, the map shows. Only a donor on the map can be called from it.
MAP_RADIUS_KM = 10.0
MAP_DONOR_LIMIT = 500

_same_donor = Limiter("manual_call_repeat", max_events=1, window_seconds=120)
_per_donor = Limiter("manual_call_donor", max_events=3, window_seconds=24 * 3600)
_per_hospital = Limiter("manual_call_hospital", max_events=1, window_seconds=24 * 3600)


def donor_state(donor: DonorNode) -> str:
    """'ready', 'recovering', or 'unavailable' (opted out of calls or on a break; the map does not say which)."""
    if not callable_now(donor):
        return "unavailable"
    return "ready" if donor.is_eligible else "recovering"


def why_not_callable(donor: Optional[DonorNode], status: Optional[str]) -> Optional[str]:
    """Why this donor cannot be called now, in words for hospital staff, or None if they can be.

    `status` is where their call stands in this request, or None if they are not part of it.
    """
    if status in {CallStatus.RINGING.value, CallStatus.ANSWERED.value}:
        return "This donor is being called right now."
    if status == CallStatus.DECLINED.value:
        return "This donor has already said no to this request."
    if status not in {None, CallStatus.NO_ANSWER.value}:
        return "This donor has already said yes."
    if donor is None:
        return "This donor has left HaemNet."
    state = donor_state(donor)
    if state == "unavailable":
        return "This donor is not taking calls at the moment."
    ready = donor.available_from
    if state == "recovering" and ready:
        return f"This donor is recovering and can donate again on {ready.day} {ready:%B %Y}."
    return None


async def _donor_for_ref(ref: str, hospital_id: str, lat: float, lng: float) -> DonorNode:
    for donor in await db_donors_near(lat, lng, MAP_RADIUS_KM, MAP_DONOR_LIMIT):
        if ref in valid_refs(str(donor.id), hospital_id):
            return donor
    raise NotFoundError("This donor is no longer on the map. Refresh it and try again.")


async def call_donor(
    dispatch: dict[str, Any], hospital_id: str, notify: Notify, *, donor_id: str | None = None, ref: str | None = None
) -> str:
    """Call one donor for an open request, adding them to it if needed. Returns their donor ID.

    `donor_id` names someone already on the request; `ref` is an unnamed dot from the map.
    """
    dispatch_id = dispatch["dispatch_id"]
    if dispatch.get("is_complete"):
        raise ConflictError("This request is closed. Open a new one to call donors.")
    lat, lng = dispatch.get("lat") or 0.0, dispatch.get("lng") or 0.0
    roster = dispatch.get("donors") or {}

    if donor_id:
        if donor_id not in roster:
            raise NotFoundError("This donor is not part of the request.")
        donor = await get_donor_by_id(donor_id)
    else:
        donor = await _donor_for_ref(ref or "", hospital_id, lat, lng)
        donor_id = str(donor.id)
    entry = roster.get(donor_id)

    reason = why_not_callable(donor, (entry.get("status") or CallStatus.RINGING.value) if entry else None)
    if reason or donor is None:
        raise ConflictError(reason or "This donor has left HaemNet.")
    if entry is None and donor.blood_group not in request_groups(dispatch.get("blood_group") or ""):
        raise ConflictError("This donor's blood group does not match the request.")

    await enforce(_same_donor, donor_id, "This donor was called a moment ago. Give them two minutes.")
    await enforce(_per_donor, donor_id, "This donor has already been called several times today.")
    _per_hospital.max_events = settings.max_manual_calls_per_hospital_day
    await enforce(_per_hospital, hospital_id, "Your hospital has reached today's limit for calling donors by hand.")

    distance_km = (entry or {}).get("distance_km")
    if entry is None:
        distance_km = round(haversine_km(lat, lng, donor.location.lat, donor.location.lng), 2)
        await dispatch_store.add_donor(dispatch_id, donor_id, distance_km)
    else:
        await dispatch_store.update_donor_status(dispatch_id, donor_id, CallStatus.RINGING)

    def update(status: CallStatus) -> DonorStatusUpdate:
        return DonorStatusUpdate(
            donor_id=donor_id, name=donor.name, status=status, distance_km=distance_km, language=donor.language
        )

    await notify(dispatch_id, update(CallStatus.RINGING))
    node = donor_node_for_call(
        donor_id,
        {"name": donor.name, "phone": donor.phone, "language": donor.language},
        dispatch.get("blood_group") or "",
        lat,
        lng,
    )
    if not await place_call(node, dispatch_id, donor_id):
        await notify(dispatch_id, update(CallStatus.NO_ANSWER))
        raise ServiceUnavailableError("The call could not be placed. Try again in a few minutes.")
    logger.info("Donor %s called by hand in dispatch %s", donor_id, dispatch_id)
    return donor_id


def reset_for_tests() -> None:
    for limiter in (_same_donor, _per_donor, _per_hospital):
        limiter.clear()
