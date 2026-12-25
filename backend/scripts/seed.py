"""Validate official sources, then atomically refresh catalogue rows."""

import csv
import json
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine, func, literal_column, select
from sqlalchemy.dialects.postgresql import insert

from app.models.v1 import dishes, restaurants


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=False)
    name: str = Field(min_length=1)
    rating: float = Field(ge=0, le=5)


class Restaurant(Row):
    id: str = Field(pattern=r"^R\d{3}$")
    city: Literal["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
    cuisine: str = Field(min_length=1)
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    open_hours: str = Field(min_length=1)
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class Dish(Row):
    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[Literal["soy", "tree_nut", "peanut", "shellfish", "egg", "dairy", "gluten"]]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)


SOURCE = Path(__file__).resolve().parents[2] / "dataset"


def validate(root=SOURCE):
    def load(name, model, count):
        rows = json.loads((root / f"{name}.json").read_bytes())
        if len(rows) != count or len({x["id"] for x in rows}) != count:
            raise ValueError(f"{name} count or duplicate ID")
        with (root / f"{name}.csv").open(encoding="utf8", newline="") as f:
            for row, record in zip(rows, csv.DictReader(f), strict=True):
                model.model_validate(row)
                if {k: ";".join(v) if isinstance(v, list) else str(v) for k, v in row.items()} != record:
                    raise ValueError("CSV mismatch " + row["id"])
        return rows

    rs = load("restaurants", Restaurant, 120)
    ds = load("dishes", Dish, 3000)
    intents = json.loads((root / "intents.json").read_bytes())
    if (
        len(intents) != 40
        or len({i["id"] for i in intents}) != 40
        or any(not all(i.get(k) for k in ["profile", "text", "expect"]) for i in intents)
    ):
        raise ValueError("Invalid intents")
    if len({r["city"] for r in rs}) != 6 or {d["restaurant_id"] for d in ds} - {r["id"] for r in rs}:
        raise ValueError("Invalid city or foreign key")
    print("Verified sources: 120 restaurants, 3000 dishes, 6 cities, 40 evaluation cases")
    return rs, ds


def seed(url):
    rs, ds = validate()
    by_id = {r["id"]: r for r in rs}
    engine = create_engine(url, hide_parameters=True)
    with engine.begin() as conn:
        for table, rows in [(restaurants, rs), (dishes, ds)]:
            for i in range(0, len(rows), 250):
                batch = rows[i : i + 250]
                if table is dishes:
                    for d in batch:
                        r = by_id[d["restaurant_id"]]
                        d["price"] *= 100
                        d["document"] = func.to_tsvector(
                            literal_column("'simple'"),
                            " ".join(
                                [
                                    d["name"],
                                    r["cuisine"],
                                    r["name"],
                                    d["veg_type"],
                                    "spicy"
                                    if d["spice_level"] >= 4
                                    else "mild"
                                    if d["spice_level"] <= 2
                                    else "medium",
                                    "jain" if d["jain_friendly"] else "",
                                ]
                            ),
                        )
                q = insert(table).values(batch)
                changes = {k: q.excluded[k] for k in batch[0] if k != "id"}
                conn.execute(q.on_conflict_do_update(index_elements=["id"], set_=changes))
            print("Processed", table.name, len(rows))
        counts = [conn.scalar(select(func.count()).select_from(t)) for t in (restaurants, dishes)] + [
            conn.scalar(select(func.count(func.distinct(restaurants.c.city))))
        ]
        if counts != [120, 3000, 6]:
            raise ValueError("Unexpected totals. Rolling back.")
    print("Committed restaurants, dishes, cities:", counts)
    engine.dispose()
    return counts


if __name__ == "__main__":
    if "--check" in sys.argv:
        validate()
    else:
        from app.core.config import settings

        settings.validate_database()
        seed(settings.database_url.get_secret_value())
