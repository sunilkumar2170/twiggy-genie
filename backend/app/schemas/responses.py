from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.schemas.requests import Profile


class PublicProfile(Profile):
    id: UUID
    provider: str
    email: str | None


class Restaurant(BaseModel):
    id: str
    name: str
    rating: float
    price: int
    price_band: int
    open_hours: str
    city: str
    lat: float
    lng: float
    cuisine: str
    eta: int
    is_open: bool
    score: float


class Dish(Restaurant):
    restaurant_name: str
    restaurant_id: str
    restaurant_rating: float
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    mode: str
    limit: int


class Line(BaseModel):
    id: UUID
    dish_id: str
    quantity: int
    name: str
    price: int


class Cart(BaseModel):
    items: list[Line]
    subtotal: int
    charges: int
    total: int
    group: bool = False
    high_value: bool
    over_budget: bool
    budget: int | None
    explicit_budget: int | None
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    eta: int | None = None
    address: str | None = None
    city: str | None = None


class Quote(Cart):
    confirmation_id: str
    expires_at: datetime


class Event(BaseModel):
    status: str
    created_at: datetime


class Order(Cart):
    id: UUID
    status: str
    created_at: datetime
    history: list[Event] | None = None
