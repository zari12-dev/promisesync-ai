"""What the login and signup pages send and receive.

A password never appears in a response model, only in a request.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.core.security import MIN_PASSWORD_LENGTH


class SignupRequest(BaseModel):
    """Creating an account.

    Either start a new organisation by naming it, or join an existing one with
    the invite code a colleague gave you — one or the other, never both.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)
    organisation_name: str | None = Field(default=None, max_length=200)
    invite_code: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def check_one_organisation_route(self):
        name = (self.organisation_name or "").strip()
        code = (self.invite_code or "").strip()
        if name and code:
            raise ValueError("give an organisation name or an invite code, not both")
        if not name and not code:
            raise ValueError("an organisation name or an invite code is required")
        return self


class LoginRequest(BaseModel):
    """Signing in. The password is not length-checked here, only compared."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1)


class UserOut(BaseModel):
    """The signed-in user and the organisation whose books they can see."""

    id: int
    email: str
    full_name: str
    created_at: datetime | None = None

    organisation_id: int
    organisation_name: str
    # Shown in the app so a colleague can be invited into this organisation
    organisation_invite_code: str
    organisation_closed: bool = False
    email_verified: bool = False


class PasswordChangeRequest(BaseModel):
    """Changing your own password while signed in."""

    model_config = ConfigDict(str_strip_whitespace=True)

    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class PasswordConfirm(BaseModel):
    """Re-entering your password to confirm something that cannot be undone."""

    password: str = Field(min_length=1)


class ForgotPasswordRequest(BaseModel):
    """Asking for a reset link."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr


class ResetPasswordRequest(BaseModel):
    """Choosing a new password from the emailed link."""

    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(min_length=1)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class TokenRequest(BaseModel):
    """A one-time token from an emailed link."""

    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(min_length=1)
