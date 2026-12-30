"""Donor location: the saved point, and live sharing on the way to the hospital."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend.api import donor_trips as api
from backend.services import donor_location, trip_sharing
from backend.tests.conftest import donor, donor_headers

PHONE = "+919000000001"
FAR = {"lat": 13.10, "lng": 80.25}  # about 4 km from the request at 13.06, 80.25
AT_HOSPITAL = {"lat": 13.0605, "lng": 80.2501}


@pytest.fixture
def trip(monkeypatch, store):
    """One donor on their way; positions and consent are kept in memory."""
    entry = store.add("dp-1", donors=[donor("d1", PHONE, status="en_route")])["donors"]["d1"]
    state = {"entry": entry, "position": None}

    async def set_sharing(dispatch_id, donor_id, sharing):
        entry["live_since"] = datetime.now(timezone.utc).isoformat() if sharing else None
        if not sharing:
            state["position"] = None
        return True

    async def set_position(dispatch_id, donor_id, lat, lng):
        state["position"] = (lat, lng)

    monkeypatch.setattr(trip_sharing, "dispatch_store", store)
    monkeypatch.setattr(trip_sharing, "db_set_live_sharing", set_sharing)
    monkeypatch.setattr(trip_sharing, "db_set_live_position", set_position)
    return state


def share(client, on=True, phone=PHONE):
    return client.post("/api/donor/trips/dp-1/sharing", headers=donor_headers(phone), json={"sharing": on})


def send(client, point=FAR, phone=PHONE):
    return client.post("/api/donor/trips/dp-1/position", headers=donor_headers(phone), json=point)


def test_nothing_is_kept_until_the_donor_turns_sharing_on(client, trip, broadcasts):
    assert send(client).json() == {"sharing": False, "reason": "off"}
    assert trip["position"] is None and broadcasts == []


def test_a_shared_position_reaches_the_hospital_and_stops_on_request(client, trip, broadcasts):
    assert share(client).status_code == 200
    assert send(client).json() == {"sharing": True, "reason": None}
    message = broadcasts[-1][1]
    assert message["type"] == "donor_location" and message["lat"] == FAR["lat"]
    assert 4 < message["distance_km"] < 5 and message["eta_minutes"] > 10
    assert "phone" not in message

    assert share(client, on=False).status_code == 200
    assert trip["position"] is None
    assert broadcasts[-1][1]["type"] == "donor_location_stopped"
    assert send(client).json()["reason"] == "off"


def test_sharing_ends_at_the_hospital(client, trip, broadcasts):
    share(client)
    assert send(client, AT_HOSPITAL).json() == {"sharing": False, "reason": "arrived"}
    assert broadcasts[-1][1] == {"type": "donor_arrived", "donor_id": "d1"}
    assert trip["position"] is None and trip["entry"]["live_since"] is None


@pytest.mark.parametrize("change", [{"status": "donated"}, {"status": "declined"}, {"closed": True}])
def test_sharing_ends_with_the_trip(client, trip, store, change):
    share(client)
    if change.get("closed"):
        store.dispatches["dp-1"]["is_complete"] = True
    else:
        trip["entry"]["status"] = change["status"]
    assert send(client).json() == {"sharing": False, "reason": "ended"}
    assert trip["position"] is None
    assert share(client).status_code == 409  # cannot be turned back on
    assert share(client, on=False).status_code == 200  # but stopping always works


def test_forgotten_sharing_ends_by_itself(client, trip):
    share(client)
    long_ago = datetime.now(timezone.utc) - trip_sharing.LONGEST_SHARE - timedelta(minutes=1)
    trip["entry"]["live_since"] = long_ago.isoformat()
    assert send(client).json() == {"sharing": False, "reason": "expired"}


@pytest.mark.parametrize("status", ["ringing", "answered", "no_answer", "declined"])
def test_sharing_needs_a_yes_first(client, trip, status):
    trip["entry"]["status"] = status
    assert share(client).status_code == 409


def test_only_the_donor_on_the_trip_can_share(client, trip):
    assert share(client, phone="+919000000099").status_code == 404
    assert send(client, phone="+919000000099").status_code == 404
    assert client.post("/api/donor/trips/dp-1/position", json=FAR).status_code == 401
    assert client.get("/api/donor/trips").status_code == 401


def test_positions_are_checked_and_rate_limited(client, trip, monkeypatch):
    share(client)
    assert send(client, {"lat": 91, "lng": 0}).status_code == 422
    monkeypatch.setattr(api._position_reports, "max_events", 1)
    assert send(client).status_code == 200
    assert send(client).status_code == 429


def test_the_app_can_list_trips(client, monkeypatch):
    async def trips(phone):
        return [{"dispatch_id": "dp-1", "sharing": False}] if phone == PHONE else []

    monkeypatch.setattr(trip_sharing, "db_trips_for_donor", trips)
    res = client.get("/api/donor/trips", headers=donor_headers(PHONE))
    assert res.json() == {"trips": [{"dispatch_id": "dp-1", "sharing": False}]}


def test_saved_location_moves_only_for_donors_who_agreed(client, monkeypatch):
    agreed, moves = {}, []

    async def set_updates(phone, value):
        agreed[phone] = value
        return phone == PHONE

    async def move(phone, lat, lng):
        if agreed.get(phone):
            moves.append((lat, lng))
        return bool(agreed.get(phone))

    monkeypatch.setattr(donor_location, "db_set_location_updates", set_updates)
    monkeypatch.setattr(donor_location, "db_move_donor", move)
    headers = donor_headers(PHONE)
    assert client.post("/api/donor/location", headers=headers, json=FAR).status_code == 409
    assert client.post("/api/donor/location/updates", headers=headers, json={"agreed": True}).status_code == 200
    assert client.post("/api/donor/location", headers=headers, json=FAR).status_code == 200
    assert client.post("/api/donor/location/updates", headers=headers, json={"agreed": False}).status_code == 200
    assert client.post("/api/donor/location", headers=headers, json=FAR).status_code == 409
    assert moves == [(FAR["lat"], FAR["lng"])]
    stranger = donor_headers("+919000000099")
    assert client.post("/api/donor/location/updates", headers=stranger, json={"agreed": True}).status_code == 404
