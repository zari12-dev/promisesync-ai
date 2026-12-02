"""What the login and signup pages send and receive.

A password never appears in a response model, only in a request.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.security import MIN_PASSWORD_LENGTH


class SignupRequest(BaseModel):
    """Creating an account."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class LoginRequest(BaseModel):
    """Signing in. The password is not length-checked here, only compared."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1)


class UserOut(BaseModel):
    """The signed-in user, as every screen sees them."""

    id: int
    email: str
    full_name: str
    created_at: datetime | None = None
