"""How long a donor must recover between whole blood donations.

India's National Blood Transfusion Council donor selection guidelines set 90 days for men and
120 days for women. A donor whose sex is not recorded waits the longer time, so a missing answer
can never bring someone back too early.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional


class Sex(str, Enum):
    MALE = "male"
    FEMALE = "female"
    UNDISCLOSED = "undisclosed"


MALE_COOLDOWN_DAYS = 90
LONGEST_COOLDOWN_DAYS = 120


def cooldown_days(sex: Optional[Sex]) -> int:
    return MALE_COOLDOWN_DAYS if sex is Sex.MALE else LONGEST_COOLDOWN_DAYS


def available_from(last_donated: Optional[datetime], sex: Optional[Sex]) -> Optional[datetime]:
    """When the donor can donate again, or None if they have no donation on record."""
    if last_donated is None:
        return None
    if last_donated.tzinfo is None:  # stored datetimes are aware; older payloads may be naive UTC
        last_donated = last_donated.replace(tzinfo=timezone.utc)
    return last_donated + timedelta(days=cooldown_days(sex))


def cooldown_cutoffs(now: datetime) -> tuple[datetime, datetime]:
    """(cutoff for men, cutoff for everyone): a donation before the cutoff no longer counts."""
    return now - timedelta(days=MALE_COOLDOWN_DAYS), now - timedelta(days=LONGEST_COOLDOWN_DAYS)
