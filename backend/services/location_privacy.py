"""What a hospital may see of a donor's location before the donor agrees to come.

Exact coordinates never leave the server. A hospital gets a point inside the donor's square of a
fixed grid about 1 km wide. The grid is the same for everyone and the point inside it is chosen
from the donor's daily reference, not from where they are, so repeated or combined readings do not
narrow it down.
"""

from __future__ import annotations

import hashlib
import hmac
import math
from datetime import datetime, timedelta, timezone

from backend.config import settings

CELL_KM = 1.0
_KM_PER_DEGREE = 111.32


def _digest(*parts: str) -> bytes:
    return hmac.new(settings.jwt_secret.encode(), "|".join(("donor-map", *parts)).encode(), hashlib.sha256).digest()


def donor_ref(donor_id: str, hospital_id: str, day: datetime) -> str:
    """A name for an unnamed dot. It changes daily and differs per hospital, so dots cannot be followed over time."""
    return _digest(hospital_id, day.date().isoformat(), donor_id).hex()[:24]


def valid_refs(donor_id: str, hospital_id: str, now: datetime | None = None) -> set[str]:
    """Today's reference and yesterday's, for a map that was opened before midnight."""
    now = now or datetime.now(timezone.utc)
    return {donor_ref(donor_id, hospital_id, now), donor_ref(donor_id, hospital_id, now - timedelta(days=1))}


def approximate_point(lat: float, lng: float, ref: str) -> tuple[float, float]:
    """A stable point somewhere in the same grid square as (lat, lng)."""
    lat_step = CELL_KM / _KM_PER_DEGREE
    row = math.floor(lat / lat_step)
    # Squares narrow towards the poles; measure each row at its middle so both edges agree.
    lng_step = lat_step / max(0.01, math.cos(math.radians((row + 0.5) * lat_step)))
    column = math.floor(lng / lng_step)
    noise = _digest("offset", ref)
    # Stay off the edges so the dot reads as inside its square.
    down, across = (0.1 + 0.8 * noise[i] / 255 for i in (0, 1))
    return round((row + down) * lat_step, 5), round((column + across) * lng_step, 5)
