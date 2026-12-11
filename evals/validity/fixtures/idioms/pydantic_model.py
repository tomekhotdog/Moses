"""Pydantic models configured both ways the documentation shows:
``model_config`` (v2) and an inner ``Config`` (v1)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Address(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    street: str
    city: str
    postcode: str = Field(min_length=3, max_length=10)


class User(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    id: int
    name: str = Field(alias="fullName")
    email: str
    address: Address | None = None
    signed_up: datetime

    @field_validator("email")
    @classmethod
    def email_has_an_at(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("not an email address")
        return value.lower()


class LegacyUser(BaseModel):
    name: str
    email: str

    class Config:
        orm_mode = True
        allow_population_by_field_name = True
