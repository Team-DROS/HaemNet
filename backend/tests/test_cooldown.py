"""Recovery time between donations: 90 days for men, 120 for women and anyone not asked yet."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend.api import donors as donors_api
from backend.schemas.cooldown import Sex, available_from, cooldown_cutoffs, cooldown_days
from backend.services import donor_profile
from backend.services.errors import NotFoundError
from backend.tests.conftest import donor_headers, matched_donor

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
PHONE = "+919000000001"


@pytest.mark.parametrize("sex, days", [(Sex.MALE, 90), (Sex.FEMALE, 120), (Sex.UNDISCLOSED, 120), (None, 120)])
def test_recovery_time_depends_on_sex_and_defaults_to_the_longer_wait(sex, days):
    assert cooldown_days(sex) == days
    assert available_from(NOW, sex) == NOW + timedelta(days=days)
    assert available_from(datetime(2026, 12, 25, 10, 0), sex) == NOW + timedelta(days=days)  # naive means UTC


def test_no_donation_on_record_means_no_wait():
    assert available_from(None, Sex.FEMALE) is None


def test_cutoffs_match_the_two_waits():
    assert cooldown_cutoffs(NOW) == (NOW - timedelta(days=90), NOW - timedelta(days=120))


@pytest.mark.parametrize(
    "sex, days_ago, eligible",
    [("male", 89, False), ("male", 91, True), ("female", 91, False), ("female", 121, True), (None, 91, False)],
)
def test_a_donor_is_eligible_only_after_their_own_wait(sex, days_ago, eligible):
    donor = matched_donor()
    donor = donor.model_copy(
        update={
            "sex": Sex(sex) if sex else None,
            "last_donated_date": datetime.now(timezone.utc) - timedelta(days=days_ago),
        }
    )
    assert donor.is_eligible is eligible


@pytest.fixture
def saved(monkeypatch):
    """One known donor; records what is written for them."""
    donor = matched_donor().model_copy(update={"last_donated_date": NOW})
    state = {"donor": donor, "writes": []}

    async def set_sex(phone, sex):
        if phone != PHONE:
            return False
        state["writes"].append(sex)
        state["donor"] = donor.model_copy(update={"sex": Sex(sex)})
        return True

    async def by_phone(phone):
        return state["donor"] if phone == PHONE else None

    monkeypatch.setattr(donor_profile, "db_set_donor_sex", set_sex)
    monkeypatch.setattr(donor_profile, "get_donor_by_phone", by_phone)
    monkeypatch.setattr(donors_api, "get_donor_by_phone", by_phone)
    return state


async def test_saving_sex_needs_a_profile(saved):
    assert (await donor_profile.save_sex(PHONE, Sex.MALE)).sex is Sex.MALE
    with pytest.raises(NotFoundError):
        await donor_profile.save_sex("+919000000099", Sex.MALE)


def test_the_app_can_save_sex_and_sees_the_new_date(client, saved):
    before = client.get(f"/api/donor/profile/{PHONE}", headers=donor_headers(PHONE)).json()["donor"]
    assert before["sex"] is None and before["cooldown_days"] == 120

    res = client.post("/api/donor/sex", headers=donor_headers(PHONE), json={"sex": "male"})
    assert res.status_code == 200
    assert res.json()["available_from"] == (NOW + timedelta(days=90)).isoformat()
    assert saved["writes"] == ["male"]


def test_sex_endpoint_rejects_other_values_and_strangers(client, saved):
    assert client.post("/api/donor/sex", headers=donor_headers(PHONE), json={"sex": "x"}).status_code == 422
    assert client.post("/api/donor/sex", json={"sex": "male"}).status_code == 401
    assert (
        client.post("/api/donor/sex", headers=donor_headers("+919000000099"), json={"sex": "male"}).status_code == 404
    )


def test_sex_is_optional_at_registration_so_older_apps_still_work(client, monkeypatch):
    seen = []

    async def register(**fields):
        seen.append(fields["sex"])

    monkeypatch.setattr(donors_api, "register_donor", register)
    body = {"name": "Asha", "phone": PHONE, "blood_group": "O-", "language": "tamil", "lat": 13.0, "lng": 80.2}
    for extra in ({}, {"sex": "female"}):
        res = client.post("/api/donor/register", headers=donor_headers(PHONE), json={**body, **extra})
        assert res.status_code == 200
    assert seen == [None, "female"]


def test_a_feature_the_database_does_not_support_answers_501(client, monkeypatch):
    async def unsupported(phone, sex):
        raise NotImplementedError("internal wording")

    monkeypatch.setattr(donor_profile, "db_set_donor_sex", unsupported)
    res = client.post("/api/donor/sex", headers=donor_headers(PHONE), json={"sex": "male"})
    assert res.status_code == 501 and "internal wording" not in res.text
