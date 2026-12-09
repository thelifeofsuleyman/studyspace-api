import re
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

MAX_SQLITE_INTEGER = 2**63 - 1
PositiveInteger = Annotated[int, Field(gt=0, le=MAX_SQLITE_INTEGER)]
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


def require_timestamp(value: object) -> object:
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        raise ValueError("Use a date and time with seconds and a UTC offset or Z")
    return value


Timestamp = Annotated[AwareDatetime, BeforeValidator(require_timestamp)]


def utc_text(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def validate_window(start_at: datetime, end_at: datetime) -> None:
    try:
        start, end = utc_text(start_at), utc_text(end_at)
    except OverflowError:
        raise ValueError("Timestamps must be representable in UTC") from None
    if start >= end:
        raise ValueError("end_at must be later than start_at")


class RoomFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_capacity: PositiveInteger | None = None
    start_at: Timestamp | None = None
    end_at: Timestamp | None = None

    @model_validator(mode="after")
    def validate_availability_window(self):
        if self.start_at is None and self.end_at is None:
            return self
        if self.start_at is None or self.end_at is None:
            raise ValueError("Provide both start_at and end_at to filter by availability")
        validate_window(self.start_at, self.end_at)
        return self


class BookingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: Annotated[int, Field(strict=True, gt=0, le=MAX_SQLITE_INTEGER)]
    start_at: Timestamp
    end_at: Timestamp

    @model_validator(mode="after")
    def validate_booking_window(self):
        validate_window(self.start_at, self.end_at)
        return self


class Room(BaseModel):
    id: int
    name: str
    building: str
    capacity: int


class Booking(BaseModel):
    id: int
    room_id: int
    start_at: AwareDatetime
    end_at: AwareDatetime


class Health(BaseModel):
    status: Literal["ok"]


class ValidationIssue(BaseModel):
    location: list[str | int]
    message: str


class ErrorDetails(BaseModel):
    status: int
    message: str
    issues: list[ValidationIssue]


class ErrorResponse(BaseModel):
    error: ErrorDetails
