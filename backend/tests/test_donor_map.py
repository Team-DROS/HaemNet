"""The hospital's donor map: what it shows, what it must not show, and calling one donor from it."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.api import donor_map as map_api
from backend.config import settings
from backend.schemas.cooldown import Sex
from backend.services import calling, donor_map, manual_call
from backend.services.geo import haversine_km
from backend.services.location_privacy import CELL_KM, approximate_point, donor_ref, valid_refs
from backend.tests.conftest import HOSPITAL, donor, matched_donor

HOSP = (13.0626, 80.2519)
NOW = datetime.now(timezone.utc)


# ── approximate positions ─────────────────────────────────────────


def test_a_dot_is_near_the_donor_but_never_reveals_where_in_the_square():
    home = (13.0675, 80.2433)  # well inside a square, so the neighbour below shares it
    point = approximate_point(*home, "ref-a")
    assert 0 < haversine_km(*home, *point) < CELL_KM * 1.5
    assert approximate_point(*home, "ref-a") == point  # asking again gives nothing new
    # Neighbours in the same square get the same dot for the same reference: their exact spot plays no part.
    assert approximate_point(home[0] + 0.0004, home[1] + 0.0004, "ref-a") == point
    assert approximate_point(*home, "ref-b") != point


@pytest.mark.parametrize("lat, lng", [(0.0, 0.0), (-33.9, 18.4), (34.1, 74.8), (89.9, 179.9)])
def test_approximation_holds_across_the_globe(lat, lng):
    assert haversine_km(lat, lng, *approximate_point(lat, lng, "r")) < CELL_KM * 1.5


def test_references_change_daily_and_differ_between_hospitals():
    today = datetime(2026, 12, 25, 23, 59, tzinfo=timezone.utc)
    ref = donor_ref("d1", "HOSP-1001", today)
    assert ref != donor_ref("d1", "HOSP-1001", today + timedelta(days=1))
    assert ref != donor_ref("d1", "HOSP-2002", today)
    assert "d1" not in ref
    assert ref in valid_refs("d1", "HOSP-1001", today + timedelta(minutes=5))  # a map left open past midnight
    assert ref not in valid_refs("d1", "HOSP-1001", today + timedelta(days=2))


# ── the map ───────────────────────────────────────────────────────


@pytest.fixture
def world(monkeypatch, store):
    """Donors near the hospital, live positions, and a phone line that records calls."""

    class World:
        donors: list = []
        live: dict = {}
        calls: list = []
        line_works = True

        def add(self, km=1.0, **fields):
            node = matched_donor(lat=HOSP[0] + km / 111.0, lng=HOSP[1]).model_copy(update=fields)
            self.donors = [*self.donors, node]
            return node

        def on_request(self, node, status="ringing", **entry):
            row = donor(str(node.id), node.phone, status=status, distance_km=1.234, name=node.name)
            store.dispatches["dp-1"]["donors"][str(node.id)] = {**row, **entry}

    world = World()

    async def near(lat, lng, radius_km, limit):
        return sorted(world.donors, key=lambda d: haversine_km(lat, lng, d.location.lat, d.location.lng))[:limit]

    async def by_ids(ids):
        return [d for d in world.donors if str(d.id) in ids]

    async def by_id(donor_id):
        return next((d for d in world.donors if str(d.id) == donor_id), None)

    async def live(dispatch_id):
        return world.live

    async def coords(hospital_id):
        return HOSP

    async def no_wait():
        return None

    class Phone:
        async def start_call(self, node, dispatch_id, callback_url):
            if not world.line_works:
                raise RuntimeError("provider down")
            world.calls = [*world.calls, (node.phone, dispatch_id)]
            return "CA-1"

    monkeypatch.setattr(donor_map, "db_donors_near", near)
    monkeypatch.setattr(donor_map, "db_get_donors", by_ids)
    monkeypatch.setattr(donor_map, "db_live_positions", live)
    monkeypatch.setattr(donor_map, "hospital_coordinates", coords)
    monkeypatch.setattr(manual_call, "db_donors_near", near)
    monkeypatch.setattr(manual_call, "get_donor_by_id", by_id)
    monkeypatch.setattr(manual_call, "dispatch_store", store)
    monkeypatch.setattr(calling, "dispatch_store", store)
    monkeypatch.setattr(calling, "wait_for_slot", no_wait)
    monkeypatch.setattr(calling, "get_telephony", lambda: Phone())
    store.add("dp-1", lat=HOSP[0], lng=HOSP[1])
    return world


async def test_dots_carry_no_name_number_id_or_exact_place(world):
    node = world.add(km=2.0, name="Asha Kumari", sex=Sex.FEMALE)
    shown = await donor_map.build_map(HOSPITAL)
    text = json.dumps(shown)
    for secret in ("Asha", node.phone, str(node.id), "female", str(node.location.lat)):
        assert secret not in text
    dot = shown["nearby"][0]
    assert set(dot) == {
        "ref", "blood_group", "lat", "lng", "distance_km", "called_first", "state", "available_from",
    }  # fmt: skip
    assert dot["distance_km"] == round(haversine_km(*HOSP, dot["lat"], dot["lng"]), 1)


async def test_dots_say_who_can_be_called(world):
    ready = world.add(blood_group="A+")
    world.add(blood_group="B+", last_donated_date=NOW - timedelta(days=100), sex=Sex.FEMALE)
    world.add(blood_group="B-", last_donated_date=NOW - timedelta(days=100), sex=Sex.MALE)
    world.add(blood_group="O+", calls_opt_out=True)
    world.add(blood_group="O-", calls_paused_until=NOW + timedelta(days=2))
    dots = {d["blood_group"]: d for d in (await donor_map.build_map(HOSPITAL))["nearby"]}
    assert ready.is_eligible
    assert {g: d["state"] for g, d in dots.items()} == {
        "A+": "ready", "B+": "recovering", "B-": "ready", "O+": "unavailable", "O-": "unavailable",
    }  # fmt: skip
    assert dots["B+"]["available_from"] == (NOW + timedelta(days=20)).date().isoformat()
    assert dots["A+"]["available_from"] is None and dots["O+"]["available_from"] is None


async def test_the_closest_ready_donors_of_each_group_are_marked(world, monkeypatch):
    monkeypatch.setattr(settings, "max_donors_per_dispatch", 2)
    world.add(km=1, last_donated_date=NOW)  # closest, but recovering
    for km in (2, 3, 4):
        world.add(km=km)
    world.add(km=5, blood_group="A+")
    dots = (await donor_map.build_map(HOSPITAL))["nearby"]
    marked = sorted((d["blood_group"], round(d["distance_km"])) for d in dots if d["called_first"])
    assert len(marked) == 3 and [g for g, _ in marked] == ["A+", "O-", "O-"]
    assert [d["ref"] for d in dots] == sorted(d["ref"] for d in dots)  # the order says nothing about distance


async def test_matched_donors_have_a_name_and_leave_the_dots(world, store):
    node = world.add()
    world.on_request(node, status="no_answer")
    shown = await donor_map.build_map(HOSPITAL, store.dispatches["dp-1"])
    assert shown["nearby"] == []
    row = shown["matched"][0]
    assert (row["name"], row["status"], row["distance_km"]) == ("Asha", "no_answer", 1.2)
    assert row["live_at"] is None and row["lat"] != node.location.lat
    assert row["can_call"] is True and "phone" not in row


LIVE = {"lat": 13.05, "lng": 80.25, "at": "2026-12-25T10:00:00+00:00"}


@pytest.mark.parametrize(
    "status, live_since, exact",
    [
        ("en_route", "2026-12-25T09:55:00+00:00", True),
        ("accepted", "2026-12-25T09:55:00+00:00", True),
        ("en_route", None, False),  # they stopped sharing a moment ago
        ("ringing", "2026-12-25T09:55:00+00:00", False),  # never without a yes
        ("donated", "2026-12-25T09:55:00+00:00", False),
    ],
)
async def test_exact_position_needs_a_yes_and_sharing_turned_on(world, store, status, live_since, exact):
    node = world.add()
    world.on_request(node, status=status, live_since=live_since)
    world.live = {str(node.id): LIVE}
    row = (await donor_map.build_map(HOSPITAL, store.dispatches["dp-1"]))["matched"][0]
    assert ((row["lat"], row["lng"]) == (LIVE["lat"], LIVE["lng"])) is exact
    assert (row["live_at"] is not None) is exact


async def test_a_closed_request_shows_no_live_position_and_no_call(world, store):
    node = world.add()
    world.on_request(node, status="en_route", live_since="2026-12-25T09:55:00+00:00")
    world.live = {str(node.id): LIVE}
    store.dispatches["dp-1"]["is_complete"] = True
    row = (await donor_map.build_map(HOSPITAL, store.dispatches["dp-1"]))["matched"][0]
    assert row["live_at"] is None and row["can_call"] is False


def test_map_endpoint_is_for_the_owning_hospital_and_is_rate_limited(client, auth_headers, world, store, monkeypatch):
    store.add("other", hospital_id="HOSP-2002")
    assert client.get("/api/map").status_code == 401
    assert client.get("/api/map", headers=auth_headers).status_code == 200
    assert client.get("/api/map?dispatch_id=dp-1", headers=auth_headers).status_code == 200
    assert client.get("/api/map?dispatch_id=other", headers=auth_headers).status_code == 403
    monkeypatch.setattr(map_api._map_reads, "max_events", 1)
    assert client.get("/api/map", headers=auth_headers).status_code == 429


# ── calling one donor ─────────────────────────────────────────────


def call(client, headers, **body):
    return client.post("/api/dispatches/dp-1/call", headers=headers, json=body)


def test_calling_an_unnamed_dot_adds_them_to_the_request(client, auth_headers, world, store, broadcasts):
    node = world.add(km=2.0)
    ref = client.get("/api/map", headers=auth_headers).json()["nearby"][0]["ref"]
    res = call(client, auth_headers, ref=ref)
    assert res.status_code == 200, res.text
    assert world.calls == [(node.phone, "dp-1")]
    entry = store.dispatches["dp-1"]["donors"][str(node.id)]
    assert entry["status"] == "ringing" and entry["distance_km"] == pytest.approx(2.0, abs=0.05)
    assert broadcasts[-1][1].name == "Asha"
    assert node.phone not in res.text


def test_a_donor_who_missed_the_call_can_be_called_again(client, auth_headers, world, store, broadcasts):
    node = world.add()
    world.on_request(node, status="no_answer")
    assert call(client, auth_headers, donor_id=str(node.id)).status_code == 200
    assert store.dispatches["dp-1"]["donors"][str(node.id)]["status"] == "ringing"
    # Pressing the button twice must not ring twice.
    store.dispatches["dp-1"]["donors"][str(node.id)]["status"] = "no_answer"
    assert call(client, auth_headers, donor_id=str(node.id)).status_code == 429
    assert len(world.calls) == 1


@pytest.mark.parametrize("status", ["ringing", "answered", "accepted", "en_route", "declined", "donated"])
def test_a_donor_who_is_on_a_call_or_has_answered_is_not_called(client, auth_headers, world, status):
    node = world.add()
    world.on_request(node, status=status)
    assert call(client, auth_headers, donor_id=str(node.id)).status_code == 409
    assert world.calls == []


@pytest.mark.parametrize(
    "fields, words",
    [
        ({"calls_opt_out": True}, "not taking calls"),
        ({"calls_paused_until": NOW + timedelta(days=1)}, "not taking calls"),
        ({"last_donated_date": NOW - timedelta(days=100)}, "can donate again on"),
        ({"blood_group": "A+"}, "blood group does not match"),
    ],
)
def test_choices_recovery_and_blood_group_block_the_call(client, auth_headers, world, fields, words):
    world.add(**fields)
    ref = client.get("/api/map", headers=auth_headers).json()["nearby"][0]["ref"]
    res = call(client, auth_headers, ref=ref)
    assert res.status_code == 409 and words in res.json()["detail"]
    assert world.calls == []


def test_calls_need_an_open_request_a_known_donor_and_one_target(client, auth_headers, world, store):
    node = world.add()
    assert call(client, auth_headers, ref="nobody").status_code == 404
    assert call(client, auth_headers, donor_id=str(node.id)).status_code == 404  # an ID that is not on the request
    assert call(client, auth_headers).status_code == 422
    assert call(client, auth_headers, donor_id="a", ref="b").status_code == 422
    assert client.post("/api/dispatches/dp-1/call", json={"ref": "x"}).status_code == 401
    store.dispatches["dp-1"]["is_complete"] = True
    assert call(client, auth_headers, donor_id=str(node.id)).status_code == 409
    assert world.calls == []


def test_a_hospital_has_a_daily_limit_for_calls_by_hand(client, auth_headers, world, monkeypatch):
    monkeypatch.setattr(settings, "max_manual_calls_per_hospital_day", 1)
    nodes = [world.add(), world.add()]
    for node in nodes:
        world.on_request(node, status="no_answer")
    codes = [call(client, auth_headers, donor_id=str(n.id)).status_code for n in nodes]
    assert codes == [200, 429]


def test_a_call_that_cannot_be_placed_is_reported(client, auth_headers, world, store, broadcasts):
    node = world.add()
    world.on_request(node, status="no_answer")
    world.line_works = False
    assert call(client, auth_headers, donor_id=str(node.id)).status_code == 503
    assert store.dispatches["dp-1"]["donors"][str(node.id)]["status"] == "no_answer"
    assert broadcasts[-1][1].status.value == "no_answer"
