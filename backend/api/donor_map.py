"""The hospital's donor map, and calling one donor from it."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator

from backend.api.auth import get_actor
from backend.api.dependencies import approved_hospital
from backend.api.dispatches import owned_dispatch
from backend.api.websockets import manager
from backend.services import hospital_platform as hp
from backend.services.donor_map import build_map
from backend.services.manual_call import call_donor
from backend.services.rate_limit import Limiter, enforce

router = APIRouter(prefix="/api", tags=["donor map"])

# The dashboard refreshes about once a minute; this leaves room for several open tabs.
_map_reads = Limiter("donor_map", max_events=60, window_seconds=60)


@router.get("/map")
async def donor_map(
    dispatch_id: Optional[str] = Query(None, max_length=64), hospital_id: str = Depends(approved_hospital)
):
    """Donors within 10 km, placed approximately, and by name the donors of one of the hospital's requests."""
    await enforce(_map_reads, hospital_id, "The map is refreshing too often. Wait a moment.")
    dispatch = await owned_dispatch(dispatch_id, hospital_id) if dispatch_id else None
    return await build_map(hospital_id, dispatch)


class CallRequest(BaseModel):
    # Exactly one: a donor already on the request, or an unnamed dot from the map.
    donor_id: Optional[str] = Field(None, max_length=64)
    ref: Optional[str] = Field(None, max_length=64)

    @model_validator(mode="after")
    def _one_target(self) -> CallRequest:
        if bool(self.donor_id) == bool(self.ref):
            raise ValueError("Send either donor_id or ref")
        return self


@router.post("/dispatches/{dispatch_id}/call")
async def call_one_donor(
    dispatch_id: str,
    payload: CallRequest,
    hospital_id: str = Depends(approved_hospital),
    actor: str = Depends(get_actor),
):
    """Place the automated call to one donor for an open request. The donor's number is never shown."""
    dispatch = await owned_dispatch(dispatch_id, hospital_id)
    donor_id = await call_donor(dispatch, hospital_id, manager.broadcast, donor_id=payload.donor_id, ref=payload.ref)
    await hp.audit(hospital_id, actor, "donor_called", f"donor={donor_id} dispatch={dispatch_id}")
    return {"status": "ok", "donor_id": donor_id}
