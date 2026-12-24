"""Donor searches start from the hospital's registered address."""

from __future__ import annotations

import pytest

from backend.services import hospital_location
from backend.services.errors import InvalidInputError
from backend.tests.conftest import HOSPITAL


@pytest.fixture
def lookups(monkeypatch):
    """A hospital whose address and geocoding result can be changed; records every lookup."""

    class Lookups:
        hospital: dict | None = {"id": HOSPITAL, "location": "Greams Road, Chennai"}
        result: tuple | None = (13.06, 80.25)
        addresses: list = []

    state = Lookups()
    state.addresses = []

    async def fake_hospital(hospital_id):
        return state.hospital

    async def fake_geocode(address):
        state.addresses.append(address)
        return state.result

    monkeypatch.setattr(hospital_location, "db_get_hospital_by_id", fake_hospital)
    monkeypatch.setattr(hospital_location, "geocode_address", fake_geocode)
    return state


@pytest.mark.asyncio
async def test_an_address_is_geocoded_once_until_it_changes(lookups):
    for _ in range(2):
        assert await hospital_location.hospital_coordinates(HOSPITAL) == (13.06, 80.25)
    lookups.hospital, lookups.result = {"id": HOSPITAL, "location": "MG Road, Bengaluru"}, (12.97, 77.59)
    assert await hospital_location.hospital_coordinates(HOSPITAL) == (12.97, 77.59)
    assert lookups.addresses == ["Greams Road, Chennai", "MG Road, Bengaluru"]


@pytest.mark.asyncio
async def test_a_failed_lookup_is_an_error_and_is_tried_again(lookups):
    lookups.result = None
    with pytest.raises(InvalidInputError):
        await hospital_location.hospital_coordinates(HOSPITAL)
    lookups.result = (13.06, 80.25)
    assert await hospital_location.hospital_coordinates(HOSPITAL) == (13.06, 80.25)


@pytest.mark.asyncio
@pytest.mark.parametrize("hospital", [None, {"id": HOSPITAL}, {"id": HOSPITAL, "location": "  "}])
async def test_a_missing_address_is_an_error_without_a_lookup(lookups, hospital):
    lookups.hospital = hospital
    with pytest.raises(InvalidInputError):
        await hospital_location.hospital_coordinates(HOSPITAL)
    assert lookups.addresses == []
