"""The donor's sex and what it decides: how long they rest between donations."""

from __future__ import annotations

from typing import Any

from backend.db_services import db_set_donor_sex, get_donor_by_id, get_donor_by_phone
from backend.schemas.cooldown import Sex, cooldown_days
from backend.schemas.models import DonorNode
from backend.services.errors import NotFoundError


async def save_sex(phone: str, sex: Sex) -> DonorNode:
    """Record the donor's sex and return their updated record."""
    if not await db_set_donor_sex(phone, sex.value):
        raise NotFoundError("Complete your donor profile first")
    donor = await get_donor_by_phone(phone)
    if donor is None:
        raise NotFoundError("Complete your donor profile first")
    return donor


async def recovery_days(donor_id: str) -> int:
    """Days this donor rests after a donation. A donor who cannot be found gets the longest wait."""
    donor = await get_donor_by_id(donor_id)
    return cooldown_days(donor.sex if donor else None)


def recovery_summary(donor: DonorNode) -> dict[str, Any]:
    """What the donor app needs to show the countdown. `sex` is None until the donor has been asked."""
    ready = donor.available_from
    return {
        "sex": donor.sex.value if donor.sex else None,
        "cooldown_days": cooldown_days(donor.sex),
        "available_from": ready.isoformat() if ready else None,
    }
