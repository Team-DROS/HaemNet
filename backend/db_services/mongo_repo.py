"""
db_services/mongo_repo — MongoDB implementation of the data layer.

Same function names, arguments and return shapes as the Neo4j repository, so
routes, the dispatch store and the orchestration graph work unchanged; the
active backend is chosen by `DB_BACKEND` (see db_services/__init__.py).

Collections
-----------
donors      _id = donor UUID. `location` is GeoJSON Point [lng, lat] with a
            2dsphere index, so "eligible donors within 10 km" is one $geoNear
            stage instead of a scan.
hospitals   _id = hospital ID (HOSP-1234).
dispatches  _id = dispatch UUID. Holds units, urgency, address, first
            acceptance, close time and whether every unit was donated.
calls       _id = "<dispatch_id>:<donor_id>", one per donor dialled, carrying
            the call status, ETA, distance and Twilio call SID.
donor_logins _id = donor phone (E.164). The bcrypt hash of the donor's
            sign-in password. Kept apart from `donors` so profile reads
            never carry it.

Timestamps are stored as UTC datetimes and returned as ISO strings, which is
what the Neo4j layer returned and what the apps parse.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pymongo import ASCENDING, GEOSPHERE, ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.db_services.mongodb import close as close_client
from backend.db_services.mongodb import get_database, ping
from backend.schemas.cooldown import Sex, cooldown_cutoffs
from backend.schemas.models import Coordinates, DonorNode

logger = logging.getLogger(__name__)

DONORS = "donors"
HOSPITALS = "hospitals"
DISPATCHES = "dispatches"
CALLS = "calls"
DONOR_LOGINS = "donor_logins"
LIVE_POSITIONS = "live_positions"

# A live position disappears this long after the donor's phone last sent one.
LIVE_POSITION_TTL_SECONDS = 15 * 60

# Statuses that mean the donor said yes, and the wider set that means the
# donor engaged at all. Shared with the history aggregation.
ACCEPT_STATUSES = ["accepted", "en_route", "completed", "donated"]
ANSWERED_STATUSES = ["answered", "declined", *ACCEPT_STATUSES]
OPEN_CALL_STATUSES = ["ringing", "answered", "no_answer"]
# Said yes and not donated yet: the only statuses in which a donor may share their live position.
TRAVELLING_STATUSES = ["accepted", "en_route", "completed"]

_indexes_ready = False


# ── helpers ───────────────────────────────────────────────────────


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """MongoDB returns naive datetimes (always UTC); make that explicit."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        utc = _as_utc(value)
        return utc.isoformat() if utc is not None else None
    return str(value)


def _parse_time(value) -> Optional[datetime]:
    """Accept a datetime or an ISO string (with or without a zone)."""
    if value is None or isinstance(value, datetime):
        return _as_utc(value)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    parsed = datetime.fromisoformat(text)
    return _as_utc(parsed)


def _call_id(dispatch_id: str, donor_id: str) -> str:
    return f"{dispatch_id}:{donor_id}"


def _doc_to_donor_node(doc: Dict[str, Any]) -> DonorNode:
    coordinates = (doc.get("location") or {}).get("coordinates") or [0.0, 0.0]
    return DonorNode(
        id=doc["_id"],
        name=doc["name"],
        phone=doc["phone"],
        blood_group=doc["blood_group"],
        language=doc.get("language") or "english",
        location=Coordinates(lat=coordinates[1], lng=coordinates[0]),
        has_app=doc.get("has_app", False),
        last_donated_date=_as_utc(doc.get("last_donated_date")),
        sex=doc.get("sex"),
        calls_opt_out=bool(doc.get("calls_opt_out", False)),
        location_updates=bool(doc.get("location_updates", False)),
        calls_paused_until=_as_utc(doc.get("calls_paused_until")),
    )


def _point(lat: float, lng: float) -> Dict[str, Any]:
    return {"type": "Point", "coordinates": [float(lng), float(lat)]}


async def ensure_indexes() -> None:
    """Create the indexes the queries rely on. Safe to call repeatedly."""
    global _indexes_ready
    if _indexes_ready:
        return
    db = get_database()
    await db[DONORS].create_index([("location", GEOSPHERE)])
    await db[DONORS].create_index([("phone", ASCENDING)], unique=True)
    await db[DONORS].create_index([("blood_group", ASCENDING)])
    await db[DISPATCHES].create_index([("hospital_id", ASCENDING), ("created_at", ASCENDING)])
    await db[DISPATCHES].create_index([("is_complete", ASCENDING)])
    await db[CALLS].create_index([("dispatch_id", ASCENDING)])
    await db[CALLS].create_index([("donor_id", ASCENDING)])
    await db[CALLS].create_index([("call_sid", ASCENDING)], sparse=True)
    # Live positions delete themselves once the donor stops sending them.
    await db[LIVE_POSITIONS].create_index([("at", ASCENDING)], expireAfterSeconds=LIVE_POSITION_TTL_SECONDS)
    await db[LIVE_POSITIONS].create_index([("dispatch_id", ASCENDING)])
    # Hospital platform: review queue by status, token lookups and audit trails.
    await db[HOSPITALS].create_index([("status", ASCENDING), ("registered_at", ASCENDING)])
    await db[HOSPITALS].create_index([("email_verification_hash", ASCENDING)], sparse=True)
    await db["hospital_audit"].create_index([("hospital_id", ASCENDING), ("at", ASCENDING)])
    _indexes_ready = True
    logger.info("MongoDB indexes ensured on %s", get_database().name)


async def close() -> None:
    """Close the shared client (called from the app's shutdown hook)."""
    global _indexes_ready
    _indexes_ready = False
    await close_client()


async def db_health() -> Dict[str, str]:
    """Liveness probe for /api/health."""
    try:
        await ping()
        return {"backend": "mongodb", "status": "connected"}
    except Exception as exc:  # noqa: BLE001 - reported, not raised, to the probe
        logger.error("MongoDB health check failed: %s", exc)
        return {"backend": "mongodb", "status": f"disconnected: {exc}"}


# ── donors ────────────────────────────────────────────────────────


def callable_filter(now: datetime) -> Dict[str, Any]:
    """Matches donors who may be called: not opted out, not on a break, and recovered from their last donation."""
    male_cutoff, everyone_cutoff = cooldown_cutoffs(now)
    return {
        "calls_opt_out": {"$ne": True},  # donors who opted out of automated calls are never called
        "calls_paused_until": {"$not": {"$gt": now}},  # nor donors on a short break
        "$or": [
            {"last_donated_date": None},
            {"last_donated_date": {"$lt": everyone_cutoff}},
            {"sex": Sex.MALE.value, "last_donated_date": {"$lt": male_cutoff}},
        ],
    }


async def find_eligible_donors(
    blood_group: str,
    lat: float,
    lng: float,
    radius_km: float = 10.0,
) -> List[DonorNode]:
    """Donors of this blood group within `radius_km` who may be called now, closest first."""
    db = get_database()
    pipeline = [
        {
            "$geoNear": {
                "near": _point(lat, lng),
                "distanceField": "distance_m",
                "maxDistance": radius_km * 1000,
                "spherical": True,
                "query": {"blood_group": blood_group, **callable_filter(_now())},
            }
        },
    ]
    cursor = await db[DONORS].aggregate(pipeline)
    donors = [_doc_to_donor_node(doc) async for doc in cursor]
    logger.info(
        "find_eligible_donors: %d matches (blood_group=%s, radius=%skm)",
        len(donors),
        blood_group,
        radius_km,
    )
    return donors


async def db_donors_near(lat: float, lng: float, radius_km: float, limit: int) -> List[DonorNode]:
    """Every donor within `radius_km`, closest first, whether or not they can be called now."""
    cursor = await get_database()[DONORS].aggregate(
        [
            {
                "$geoNear": {
                    "near": _point(lat, lng),
                    "distanceField": "distance_m",
                    "maxDistance": radius_km * 1000,
                    "spherical": True,
                }
            },
            {"$limit": limit},
        ]
    )
    return [_doc_to_donor_node(doc) async for doc in cursor]


async def db_get_donors(donor_ids: List[str]) -> List[DonorNode]:
    """The donors with these IDs, in no particular order. Unknown IDs are left out."""
    cursor = get_database()[DONORS].find({"_id": {"$in": donor_ids}})
    return [_doc_to_donor_node(doc) async for doc in cursor]


async def db_eligible_counts_by_group(
    lat: float,
    lng: float,
    radius_km: float = 10.0,
) -> Dict[str, int]:
    """How many donors of each blood group could be called right now."""
    db = get_database()
    pipeline: list[dict[str, Any]] = [
        {
            "$geoNear": {
                "near": _point(lat, lng),
                "distanceField": "distance_m",
                "maxDistance": radius_km * 1000,
                "spherical": True,
                "query": callable_filter(_now()),
            }
        },
        {"$group": {"_id": "$blood_group", "available": {"$sum": 1}}},
    ]
    cursor = await db[DONORS].aggregate(pipeline)
    return {doc["_id"]: doc["available"] async for doc in cursor}


async def get_donor_by_id(donor_id: str) -> Optional[DonorNode]:
    doc = await get_database()[DONORS].find_one({"_id": donor_id})
    return _doc_to_donor_node(doc) if doc else None


async def get_donor_by_phone(phone: str) -> Optional[DonorNode]:
    doc = await get_database()[DONORS].find_one({"phone": phone})
    return _doc_to_donor_node(doc) if doc else None


async def get_donor_push_token(donor_id: str) -> Optional[str]:
    doc = await get_database()[DONORS].find_one({"_id": donor_id}, {"push_token": 1})
    return (doc or {}).get("push_token")


async def db_set_donor_push_token(phone: str, token: Optional[str]) -> bool:
    """
    Store (or with None, forget) the Expo push token of the donor with this phone.

    A token belongs to one phone, so if another account last signed in on the same device
    it stops receiving that device's alerts. False if there is no such donor.
    """
    donors = get_database()[DONORS]
    if token is None:
        result = await donors.update_one({"phone": phone}, {"$unset": {"push_token": ""}})
        return result.matched_count > 0
    await donors.update_many({"push_token": token, "phone": {"$ne": phone}}, {"$unset": {"push_token": ""}})
    result = await donors.update_one({"phone": phone}, {"$set": {"push_token": token, "has_app": True}})
    return result.matched_count > 0


async def register_donor(
    name: str,
    phone: str,
    blood_group: str,
    language: str,
    lat: float,
    lng: float,
    last_donated_date: Optional[str] = None,
    push_token: Optional[str] = None,
    calls_consent: Optional[bool] = None,
    sex: Optional[str] = None,
) -> DonorNode:
    """
    Create or update the donor with this phone number.

    Editing a profile must never clear `last_donated_date` or `sex`: that would
    silently change or lift the cooldown, so each is only written when supplied
    (older app versions do not send `sex`).
    """
    update: Dict[str, Any] = {
        "$set": {
            "name": name,
            "blood_group": blood_group,
            "language": language,
            "location": _point(lat, lng),
            "has_app": True,
            "updated_at": _now(),
        },
        "$setOnInsert": {"_id": str(uuid4()), "phone": phone, "created_at": _now()},
    }
    donated = _parse_time(last_donated_date)
    if donated is not None:
        update["$set"]["last_donated_date"] = donated
    if push_token:
        update["$set"]["push_token"] = push_token
    if sex:
        update["$set"]["sex"] = Sex(sex).value
    if calls_consent is True:
        update["$set"]["calls_consent_at"] = _now()
        update["$set"]["calls_opt_out"] = False
    elif calls_consent is False:
        update["$set"]["calls_opt_out"] = True

    doc = await get_database()[DONORS].find_one_and_update(
        {"phone": phone},
        update,
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    if doc is None:  # an upsert always returns the document
        raise RuntimeError("Donor upsert returned no document")
    logger.info("Donor registered/updated: phone=%s", phone)
    return _doc_to_donor_node(doc)


async def update_donation_date(donor_id: str, donated_at: Optional[datetime] = None) -> bool:
    """Start the donor's recovery window. False if no such donor."""
    ts = _as_utc(donated_at) or _now()
    result = await get_database()[DONORS].update_one(
        {"_id": donor_id},
        {"$set": {"last_donated_date": ts}},
    )
    if result.matched_count:
        logger.info("Donation logged for donor %s at %s", donor_id, ts.isoformat())
        return True
    logger.warning("update_donation_date: donor %s not found", donor_id)
    return False


async def db_get_donor_password_hash(phone: str) -> Optional[str]:
    doc = await get_database()[DONOR_LOGINS].find_one({"_id": phone}, {"password_hash": 1})
    return (doc or {}).get("password_hash")


async def db_create_donor_password(phone: str, password_hash: str) -> bool:
    """Store the first password for this phone. False if one already exists."""
    now = _now()
    try:
        await get_database()[DONOR_LOGINS].insert_one(
            {"_id": phone, "password_hash": password_hash, "created_at": now, "updated_at": now}
        )
        return True
    except DuplicateKeyError:
        return False


async def db_clear_donor_password(phone: str) -> bool:
    """Forget the password so the owner can create a new one (admin reset)."""
    result = await get_database()[DONOR_LOGINS].delete_one({"_id": phone})
    return bool(result.deleted_count)


async def db_set_donor_sex(phone: str, sex: str) -> bool:
    """Record the donor's sex, which sets their cooldown. False if there is no such donor."""
    result = await get_database()[DONORS].update_one({"phone": phone}, {"$set": {"sex": Sex(sex).value}})
    return result.matched_count > 0


async def db_set_location_updates(phone: str, agreed: bool) -> bool:
    """Record whether the app may update this donor's saved location. False if there is no such donor."""
    result = await get_database()[DONORS].update_one(
        {"phone": phone}, {"$set": {"location_updates": bool(agreed), "location_updates_at": _now()}}
    )
    return result.matched_count > 0


async def db_move_donor(phone: str, lat: float, lng: float) -> bool:
    """Replace the saved location, only for a donor who agreed to updates. False if nothing was changed."""
    result = await get_database()[DONORS].update_one(
        {"phone": phone, "location_updates": True},
        {"$set": {"location": _point(lat, lng), "location_at": _now()}},
    )
    return result.matched_count > 0


async def db_set_calls_opt_out(phone: str, opt_out: bool) -> bool:
    """Stop (or resume) automated calls to this donor. False if there is no such donor."""
    fields: Dict[str, Any] = {"calls_opt_out": bool(opt_out), "calls_preference_at": _now()}
    if not opt_out:
        fields["calls_consent_at"] = _now()
    result = await get_database()[DONORS].update_one({"phone": phone}, {"$set": fields})
    return result.matched_count > 0


async def db_set_calls_paused_until(phone: str, until: Optional[datetime]) -> bool:
    """Pause automated calls to this donor until `until`, or with None, end the pause early."""
    fields: Dict[str, Any] = {"calls_preference_at": _now()}
    if until is None:
        update: Dict[str, Any] = {"$set": fields, "$unset": {"calls_paused_until": ""}}
    else:
        update = {"$set": {**fields, "calls_paused_until": _as_utc(until)}}
    result = await get_database()[DONORS].update_one({"phone": phone}, update)
    return result.matched_count > 0


async def delete_donor(phone: str) -> bool:
    # Forget the password too, so the number can join again from scratch.
    await get_database()[DONOR_LOGINS].delete_one({"_id": phone})
    donor = await get_database()[DONORS].find_one_and_delete({"phone": phone}, {"_id": 1})
    if donor:
        await get_database()[LIVE_POSITIONS].delete_many({"donor_id": donor["_id"]})
        logger.info("Donor deleted: phone=%s", phone)
        return True
    return False


# ── dispatches and call sessions ──────────────────────────────────


async def db_create_dispatch(
    dispatch_id: str,
    hospital_id: str,
    blood_group: str,
    lat: float,
    lng: float,
    roster: list,
    units: int = 1,
    urgency: str = "urgent",
    address: str = "",
) -> None:
    """Record a dispatch and one call session per rostered donor."""
    db = get_database()
    await db[DISPATCHES].update_one(
        {"_id": dispatch_id},
        {
            "$set": {
                "hospital_id": hospital_id,
                "blood_group": blood_group,
                "lat": lat,
                "lng": lng,
                "units": units,
                "urgency": urgency,
                "address": address,
                "is_complete": False,
            },
            "$setOnInsert": {"created_at": _now(), "fulfilled": False},
        },
        upsert=True,
    )
    entries = [entry if isinstance(entry, dict) else {"id": entry, "distance_km": None} for entry in roster]
    for entry in entries:
        donor_id = entry["id"]
        await db[CALLS].update_one(
            {"_id": _call_id(dispatch_id, donor_id)},
            {
                "$set": {"distance_km": entry.get("distance_km")},
                "$setOnInsert": {
                    "dispatch_id": dispatch_id,
                    "donor_id": donor_id,
                    "status": "ringing",
                    "eta_minutes": None,
                    "call_sid": None,
                    "created_at": _now(),
                },
            },
            upsert=True,
        )


async def db_add_donor_to_dispatch(dispatch_id: str, donor_id: str, distance_km: Optional[float]) -> bool:
    """Add one donor to an existing dispatch. False if they were already on it."""
    try:
        await get_database()[CALLS].insert_one(
            {
                "_id": _call_id(dispatch_id, donor_id),
                "dispatch_id": dispatch_id,
                "donor_id": donor_id,
                "distance_km": distance_km,
                "status": "ringing",
                "eta_minutes": None,
                "call_sid": None,
                "created_at": _now(),
            }
        )
        return True
    except DuplicateKeyError:
        return False


# ── live position during a trip ───────────────────────────────────


async def db_set_live_sharing(dispatch_id: str, donor_id: str, sharing: bool) -> bool:
    """Record that the donor started or stopped sharing. Stopping deletes their position at once."""
    db = get_database()
    call_id = _call_id(dispatch_id, donor_id)
    if sharing:
        update: Dict[str, Any] = {"$set": {"live_since": _now()}, "$unset": {"live_ended_at": ""}}
    else:
        update = {"$set": {"live_ended_at": _now()}, "$unset": {"live_since": ""}}
        await db[LIVE_POSITIONS].delete_one({"_id": call_id})
    result = await db[CALLS].update_one({"_id": call_id}, update)
    return result.matched_count > 0


async def db_set_live_position(dispatch_id: str, donor_id: str, lat: float, lng: float) -> None:
    """Keep the donor's latest position, replacing the previous one. No trail is stored."""
    await get_database()[LIVE_POSITIONS].replace_one(
        {"_id": _call_id(dispatch_id, donor_id)},
        {"dispatch_id": dispatch_id, "donor_id": donor_id, "lat": lat, "lng": lng, "at": _now()},
        upsert=True,
    )


async def db_live_positions(dispatch_id: str) -> Dict[str, Dict[str, Any]]:
    """Latest position of each donor sharing in this dispatch, by donor ID."""
    # MongoDB clears expired documents about once a minute, so leave out any it has not reached yet.
    fresh = _now() - timedelta(seconds=LIVE_POSITION_TTL_SECONDS)
    cursor = get_database()[LIVE_POSITIONS].find({"dispatch_id": dispatch_id, "at": {"$gt": fresh}})
    return {d["donor_id"]: {"lat": d["lat"], "lng": d["lng"], "at": _iso(d["at"])} async for d in cursor}


async def db_register_call_sid(call_sid: str, dispatch_id: str, donor_id: str) -> None:
    await get_database()[CALLS].update_one(
        {"_id": _call_id(dispatch_id, donor_id)},
        {"$set": {"call_sid": call_sid}},
    )


async def db_get_dispatch(dispatch_id: str) -> Optional[dict]:
    db = get_database()
    dispatch = await db[DISPATCHES].find_one({"_id": dispatch_id})
    if not dispatch:
        return None

    calls = [c async for c in db[CALLS].find({"dispatch_id": dispatch_id})]
    donor_ids = [c["donor_id"] for c in calls]
    donors_by_id = {d["_id"]: d async for d in db[DONORS].find({"_id": {"$in": donor_ids}})}

    donors: Dict[str, Dict[str, Any]] = {}
    for call in calls:
        donor = donors_by_id.get(call["donor_id"], {})
        donors[call["donor_id"]] = {
            "call_sid": call.get("call_sid"),
            "status": call.get("status"),
            "eta_minutes": call.get("eta_minutes"),
            "distance_km": call.get("distance_km"),
            "donor_id": call["donor_id"],
            "name": donor.get("name"),
            "phone": donor.get("phone"),
            "has_app": donor.get("has_app"),
            "language": donor.get("language"),
            "live_since": _iso(call.get("live_since")),
        }

    return {
        "dispatch_id": dispatch["_id"],
        "hospital_id": dispatch.get("hospital_id"),
        "blood_group": dispatch.get("blood_group"),
        "lat": dispatch.get("lat"),
        "lng": dispatch.get("lng"),
        "created_at": _iso(dispatch.get("created_at")),
        "is_complete": bool(dispatch.get("is_complete")),
        "units": dispatch.get("units") or 1,
        "urgency": dispatch.get("urgency") or "urgent",
        "address": dispatch.get("address") or "",
        "donors": donors,
    }


async def db_get_by_call_sid(call_sid: str) -> Optional[tuple[str, str]]:
    call = await get_database()[CALLS].find_one({"call_sid": call_sid})
    if not call:
        return None
    return call["dispatch_id"], call["donor_id"]


async def db_update_donor_status(
    dispatch_id: str,
    donor_id: str,
    status: str,
    eta_minutes: Optional[int] = None,
) -> bool:
    """Move one donor's call along. Records the dispatch's first acceptance."""
    db = get_database()
    changes: Dict[str, Any] = {"status": status, "updated_at": _now()}
    if eta_minutes is not None:
        changes["eta_minutes"] = eta_minutes
    result = await db[CALLS].update_one({"_id": _call_id(dispatch_id, donor_id)}, {"$set": changes})
    if not result.matched_count:
        return False

    if status not in TRAVELLING_STATUSES:
        await db[LIVE_POSITIONS].delete_one({"_id": _call_id(dispatch_id, donor_id)})
    if status in ACCEPT_STATUSES:
        # {field: None} also matches documents where the field is absent.
        await db[DISPATCHES].update_one(
            {"_id": dispatch_id, "first_accept_at": None},
            {"$set": {"first_accept_at": _now()}},
        )
    return True


async def db_mark_complete(dispatch_id: str, fulfilled: bool = False) -> None:
    """Close a dispatch. `fulfilled` records that every unit was donated."""
    db = get_database()
    changes: Dict[str, Any] = {"is_complete": True}
    if fulfilled:
        changes["fulfilled"] = True
    await db[DISPATCHES].update_one({"_id": dispatch_id}, {"$set": changes})
    # Nobody is on their way to a closed request: stop every live position.
    await db[LIVE_POSITIONS].delete_many({"dispatch_id": dispatch_id})
    await db[CALLS].update_many(
        {"dispatch_id": dispatch_id, "live_since": {"$ne": None}},
        {"$set": {"live_ended_at": _now()}, "$unset": {"live_since": ""}},
    )
    await db[DISPATCHES].update_one(
        {"_id": dispatch_id, "closed_at": None},
        {"$set": {"closed_at": _now()}},
    )


async def db_remove_dispatch(dispatch_id: str) -> None:
    db = get_database()
    await db[LIVE_POSITIONS].delete_many({"dispatch_id": dispatch_id})
    await db[CALLS].delete_many({"dispatch_id": dispatch_id})
    await db[DISPATCHES].delete_one({"_id": dispatch_id})


async def db_active_count() -> int:
    return await get_database()[DISPATCHES].count_documents({"is_complete": False})


async def db_summary() -> List[dict]:
    db = get_database()
    rows = []
    async for dispatch in db[DISPATCHES].find().sort("created_at", -1):
        rows.append(
            {
                "dispatch_id": dispatch["_id"],
                "donors": await db[CALLS].count_documents({"dispatch_id": dispatch["_id"]}),
                "is_complete": bool(dispatch.get("is_complete")),
                "created_at": _iso(dispatch.get("created_at")),
            }
        )
    return rows


async def db_active_dispatch_ids(hospital_id: str, limit: int = 20) -> List[str]:
    cursor = (
        get_database()[DISPATCHES]
        .find(
            {"hospital_id": hospital_id, "is_complete": False},
            {"_id": 1},
        )
        .sort("created_at", -1)
        .limit(limit)
    )
    return [doc["_id"] async for doc in cursor]


async def db_dispatch_history(hospital_id: str, since_iso: str, limit: int = 500) -> List[dict]:
    """Every dispatch this hospital raised since `since_iso`, with outcomes."""
    since = _parse_time(since_iso)
    db = get_database()
    query: Dict[str, Any] = {"hospital_id": hospital_id}
    if since is not None:
        query["created_at"] = {"$gte": since}

    rows = []
    cursor = db[DISPATCHES].find(query).sort("created_at", -1).limit(limit)
    async for dispatch in cursor:
        statuses = [
            c.get("status")
            async for c in db[CALLS].find(
                {"dispatch_id": dispatch["_id"]},
                {"status": 1},
            )
        ]
        rows.append(
            {
                "dispatch_id": dispatch["_id"],
                "blood_group": dispatch.get("blood_group"),
                "units": dispatch.get("units") or 1,
                "urgency": dispatch.get("urgency") or "urgent",
                "created_at": _iso(dispatch.get("created_at")),
                "first_accept_at": _iso(dispatch.get("first_accept_at")),
                "closed_at": _iso(dispatch.get("closed_at")),
                "is_complete": bool(dispatch.get("is_complete")),
                "fulfilled": bool(dispatch.get("fulfilled")),
                "matched": len(statuses),
                "answered": sum(1 for s in statuses if s in ANSWERED_STATUSES),
                "accepted": sum(1 for s in statuses if s in ACCEPT_STATUSES),
                "donated": sum(1 for s in statuses if s == "donated"),
            }
        )
    return rows


async def db_requests_for_donor(phone: str) -> List[dict]:
    """Open requests this donor was matched to and has not yet decided on."""
    return await _open_dispatches_for_donor(phone, OPEN_CALL_STATUSES)


async def db_trips_for_donor(phone: str) -> List[dict]:
    """Open requests this donor said yes to and has not donated for yet."""
    return await _open_dispatches_for_donor(phone, TRAVELLING_STATUSES)


async def _open_dispatches_for_donor(phone: str, statuses: List[str]) -> List[dict]:
    db = get_database()
    donor = await db[DONORS].find_one({"phone": phone}, {"_id": 1})
    if not donor:
        return []

    # Three batched queries instead of two per open call: the donor app polls
    # this endpoint, so per-call lookups added up quickly.
    calls = [c async for c in db[CALLS].find({"donor_id": donor["_id"], "status": {"$in": statuses}})]
    if not calls:
        return []
    dispatches = {
        d["_id"]: d
        async for d in db[DISPATCHES].find({"_id": {"$in": [c["dispatch_id"] for c in calls]}, "is_complete": False})
    }
    hospital_ids = list({d.get("hospital_id") for d in dispatches.values()})
    hospitals = {
        h["_id"]: h async for h in db[HOSPITALS].find({"_id": {"$in": hospital_ids}}, {"name": 1, "location": 1})
    }

    rows = []
    for call in calls:
        dispatch = dispatches.get(call["dispatch_id"])
        if not dispatch:
            continue
        hospital = hospitals.get(dispatch.get("hospital_id"))
        rows.append(
            {
                "dispatch_id": dispatch["_id"],
                "donor_id": donor["_id"],
                "status": call.get("status"),
                "sharing": bool(call.get("live_since")),
                "distance_km": call.get("distance_km"),
                "blood_group": dispatch.get("blood_group"),
                "units": dispatch.get("units") or 1,
                "urgency": dispatch.get("urgency") or "urgent",
                "created_at": _iso(dispatch.get("created_at")),
                "lat": dispatch.get("lat"),
                "lng": dispatch.get("lng"),
                "hospital_name": (hospital or {}).get("name") or dispatch.get("hospital_id"),
                "address": dispatch.get("address") or (hospital or {}).get("location") or "",
            }
        )
    rows.sort(key=lambda r: r["created_at"] or "", reverse=True)
    return rows


# ── hospitals ─────────────────────────────────────────────────────


def _hospital_out(doc: Optional[Dict[str, Any]]) -> Optional[dict]:
    if not doc:
        return None
    out = dict(doc)
    out["id"] = out.pop("_id")
    return out


async def db_create_hospital(id: str, name: str, location: str, phone: str, password_hash: str) -> dict:
    doc = await get_database()[HOSPITALS].find_one_and_update(
        {"_id": id},
        {"$set": {"name": name, "location": location, "phone": phone, "password_hash": password_hash}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    created = _hospital_out(doc)
    if created is None:  # an upsert always returns the document
        raise RuntimeError("Hospital upsert returned no document")
    return created


async def db_get_hospital_by_id(id: str) -> Optional[dict]:
    return _hospital_out(await get_database()[HOSPITALS].find_one({"_id": id}))
