from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.guardrails.policy import normalize

City = Literal["Bengaluru", "Mumbai", "Chennai", "Pune", "Hyderabad", "Delhi"]
Diet = Literal["veg", "nonveg", "jain", "eggetarian"]
Money = Annotated[int, Field(strict=True, gt=0, le=1000000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Evaluation(Input):
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: City
    budget: Money | None = None
    _normalize = field_validator("allergens")(normalize)


class Profile(Evaluation):
    full_name: str = Field("", max_length=100)
    address: str = Field("", max_length=300)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    preferred_cuisines: list[Annotated[str, Field(max_length=60)]] = Field(
        default_factory=list, max_length=20
    )
    spice_preference: int | None = Field(None, ge=0, le=5)

    @model_validator(mode="after")
    def check(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Coordinates must be supplied together")
        return self


class Credentials(Input):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: SecretStr = Field(min_length=8, max_length=128)


class Refresh(Input):
    refresh_token: SecretStr


class Quantity(Input):
    quantity: int = Field(strict=True, ge=1, le=50)


class Add(Quantity):
    dish_id: str = Field(pattern=r"^D\d{4}$")


class Restrictions(Input):
    budget: Money | None = None
    max_eta: int | None = Field(None, ge=1, le=1440)
    diet: Diet | None = None
    allergens: list[str] = Field(default_factory=list, max_length=30)
    _normalize = field_validator("allergens")(normalize)


class CartChange(Input):
    action: Literal["set", "remove", "clear", "replace", "restrict", "reorder"]
    item_id: UUID | None = None
    dish_id: str | None = Field(None, pattern=r"^D\d{4}$")
    quantity: int = Field(1, strict=True, ge=1, le=50)
    order_id: UUID | None = None

    @model_validator(mode="after")
    def complete(self):
        if self.action in ("set", "remove", "replace") and not self.item_id:
            raise ValueError("Select an item")
        if self.action == "replace" and not self.dish_id:
            raise ValueError("Select a replacement")
        if self.action == "reorder" and not self.order_id:
            raise ValueError("Select a previous order")
        return self


class Preview(Input):
    budget: Money | None = None


class Place(Input):
    confirmation_id: SecretStr = Field(min_length=32, max_length=128)
    idempotency_key: UUID
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("Explicit confirmation required")
        return value

    approve_budget: bool = Field(False, strict=True)
    approve_high_value: bool = Field(False, strict=True)
