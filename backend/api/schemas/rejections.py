from typing import Literal

from pydantic import BaseModel, ConfigDict

RejectionReason = Literal["not_interested", "date", "location", "price"]


class RejectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: RejectionReason | None = None


class RejectionResponse(BaseModel):
    event_id: int
    rejected: bool
    reason: RejectionReason | None
