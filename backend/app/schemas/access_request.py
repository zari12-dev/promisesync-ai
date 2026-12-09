"""What a request to be let in looks like over the wire."""

from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class AccessRequestIn(BaseModel):
    """What a stranger sends. Deliberately small — this is a public form."""

    full_name: str = Field(min_length=1, max_length=200)
    organisation_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    note: str | None = Field(default=None, max_length=2000)


class AccessRequestOut(BaseModel):
    """What a reviewer sees.

    The invite code is included so it can be passed on by hand when email is
    not set up yet, or when the message never arrived.
    """

    id: int
    full_name: str
    organisation_name: str
    email: str
    note: str | None
    status: str
    created_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    decision_note: str | None
    invite_code: str | None


class DeclineRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ApprovalOut(BaseModel):
    """The result of letting somebody in."""

    organisation_name: str
    invite_code: str
    email_sent: bool
