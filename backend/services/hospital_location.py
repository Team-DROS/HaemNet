"""Where a hospital is on the map: the point every donor search starts from.

The point comes from the hospital's registered address. The ward or delivery location typed
on a request ("Trauma Bay 2") only tells donors where to go and must never be geocoded.
"""

from __future__ import annotations

from backend.db_services import db_get_hospital_by_id
from backend.services.errors import InvalidInputError
from backend.services.geocoding import geocode_address

# Registered address -> (lat, lng), for the life of the process. Keyed by address, so a
# corrected address is looked up again. Failures are not kept.
_coords_by_address: dict[str, tuple[float, float]] = {}


async def hospital_coordinates(hospital_id: str) -> tuple[float, float]:
    """(lat, lng) of the hospital's registered address. Raises InvalidInputError if it cannot be located."""
    hospital = await db_get_hospital_by_id(hospital_id)
    address = ((dict(hospital).get("location") if hospital else None) or "").strip()
    coords = _coords_by_address.get(address)
    if coords is None and address:
        coords = await geocode_address(address)
        if coords:
            _coords_by_address[address] = coords
    if not coords:
        raise InvalidInputError(
            "Your hospital's registered address could not be located on the map. "
            "Try again in a minute, or contact HaemNet to correct the address."
        )
    return coords


def reset_for_tests() -> None:
    _coords_by_address.clear()
