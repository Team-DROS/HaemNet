"""What the hospital's donor map shows.

Donors who are not part of the open request are unnamed dots. Matched donors have a name and call
status. Both are placed approximately (see `location_privacy`). Only a donor who said yes and turned
on live sharing is shown where they really are.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Optional

from backend.config import settings
from backend.db_services import db_donors_near, db_get_donors, db_live_positions
from backend.schemas.models import CallStatus, DonorNode
from backend.services.geo import haversine_km, travel_minutes
from backend.services.hospital_location import hospital_coordinates
from backend.services.location_privacy import approximate_point, donor_ref
from backend.services.manual_call import MAP_DONOR_LIMIT, MAP_RADIUS_KM, donor_state, why_not_callable

TRAVELLING = {CallStatus.ACCEPTED.value, CallStatus.EN_ROUTE.value, CallStatus.COMPLETED.value}


def _one_decimal(km: Optional[float]) -> Optional[float]:
    return None if km is None else round(km, 1)


def _recovery(donor: DonorNode) -> dict[str, Any]:
    ready = donor.available_from
    recovering = ready is not None and not donor.is_eligible
    return {"state": donor_state(donor), "available_from": ready.date().isoformat() if ready and recovering else None}


def _nearby(donors: list[DonorNode], hospital_id: str, lat: float, lng: float) -> list[dict[str, Any]]:
    """Unnamed dots. `donors` is closest first; `called_first` marks who a request for their group would call."""
    now = datetime.now(timezone.utc)
    ready_so_far: Counter[str] = Counter()
    dots = []
    for donor in donors:
        ref = donor_ref(str(donor.id), hospital_id, now)
        recovery = _recovery(donor)
        ready = recovery["state"] == "ready"
        ready_so_far[donor.blood_group] += ready
        dot_lat, dot_lng = approximate_point(donor.location.lat, donor.location.lng, ref)
        dots.append(
            {
                "ref": ref,
                "blood_group": donor.blood_group,
                "lat": dot_lat,
                "lng": dot_lng,
                # Measured to the approximate point, so it gives nothing more away.
                "distance_km": round(haversine_km(lat, lng, dot_lat, dot_lng), 1),
                "called_first": ready and ready_so_far[donor.blood_group] <= settings.max_donors_per_dispatch,
                **recovery,
            }
        )
    # Sorted by reference: the database's closest-first order would hint at exact distances.
    return sorted(dots, key=lambda dot: dot["ref"])


async def _matched(dispatch: dict[str, Any], hospital_id: str) -> list[dict[str, Any]]:
    """The request's own donors, by name, with an exact position only while they share it."""
    entries: dict[str, dict[str, Any]] = dispatch.get("donors") or {}
    open_request = not dispatch.get("is_complete")
    sharing = open_request and any(e.get("live_since") for e in entries.values())
    donors, live = await asyncio.gather(
        db_get_donors(list(entries)), db_live_positions(dispatch["dispatch_id"]) if sharing else _nothing()
    )
    by_id = {str(donor.id): donor for donor in donors}
    now = datetime.now(timezone.utc)
    rows = []
    for donor_id, entry in entries.items():
        donor = by_id.get(donor_id)
        if donor is None:  # deleted their account since
            continue
        status = entry.get("status") or CallStatus.RINGING.value
        reason = why_not_callable(donor, status) if open_request else "This request is closed."
        row = {
            "donor_id": donor_id,
            "name": donor.name,
            "blood_group": donor.blood_group,
            "status": status,
            "distance_km": _one_decimal(entry.get("distance_km")),
            "eta_minutes": entry.get("eta_minutes"),
            "live_at": None,
            "can_call": reason is None,
            "call_note": reason,
            **_recovery(donor),
        }
        # `live_since` is the donor's consent: a position without it (they just stopped) is never shown.
        position = live.get(donor_id) if entry.get("live_since") and status in TRAVELLING else None
        if position:
            km = haversine_km(dispatch.get("lat") or 0.0, dispatch.get("lng") or 0.0, position["lat"], position["lng"])
            row |= {
                "lat": position["lat"],
                "lng": position["lng"],
                "live_at": position["at"],
                "distance_km": round(km, 1),
                "eta_minutes": travel_minutes(km),
            }
        else:
            ref = donor_ref(donor_id, hospital_id, now)
            row["lat"], row["lng"] = approximate_point(donor.location.lat, donor.location.lng, ref)
        rows.append(row)
    rows.sort(key=lambda r: (r["distance_km"] is None, r["distance_km"] or 0))
    return rows


async def _nothing() -> dict[str, dict[str, Any]]:
    return {}


async def build_map(hospital_id: str, dispatch: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Everything the map draws, for this hospital and, when given, one of its requests."""
    lat, lng = await hospital_coordinates(hospital_id)
    donors, matched = await asyncio.gather(
        db_donors_near(lat, lng, MAP_RADIUS_KM, MAP_DONOR_LIMIT),
        _matched(dispatch, hospital_id) if dispatch else _no_rows(),
    )
    on_request = {row["donor_id"] for row in matched}
    return {
        "hospital": {"lat": lat, "lng": lng},
        "radius_km": MAP_RADIUS_KM,
        "calls_per_request": settings.max_donors_per_dispatch,
        "truncated": len(donors) >= MAP_DONOR_LIMIT,
        "nearby": _nearby([d for d in donors if str(d.id) not in on_request], hospital_id, lat, lng),
        "matched": matched,
    }


async def _no_rows() -> list[dict[str, Any]]:
    return []
