import asyncio
import time
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, field_validator
from sqlalchemy import case, func, literal_column, select

from app.core.config import settings as cfg
from app.core.tracing import span
from app.guardrails.policy import normalize
from app.models.v1 import dishes as d
from app.models.v1 import restaurants as r
from app.models.v1 import vectors as v
from app.schemas.requests import City, Diet, Input
from app.search import embedding
from app.search.constraints import constraints
from app.services.delivery import eta


class Filters(Input):
    city: City | None = None
    cuisine: str = ""
    restaurant_name: str = ""
    dish_name: str = ""
    diet: Diet | None = None
    vegetarian: bool | None = None
    jain_friendly: bool | None = None
    egg: bool | None = None
    min_price: int = Field(0, ge=0, le=1000000)
    max_price: int = Field(1000000, ge=0, le=1000000)
    min_rating: float = Field(0, ge=0, le=5)
    max_eta: int = Field(1440, gt=0)
    min_spice: int = Field(0, ge=0, le=5)
    max_spice: int = Field(5, ge=0, le=5)
    spice_level: int | None = Field(None, ge=0, le=5)
    allergens: list[str] = Field(default_factory=list)
    is_open: bool | None = None
    sort: Literal["relevance", "rating", "price", "eta", "name"] = "relevance"
    page: int = Field(1, ge=1)
    limit: int = Field(12, ge=1, le=100)
    q: str = Field("", max_length=200)
    _normalize = field_validator("allergens")(normalize)


def dietary(diet):
    if diet == "jain":
        return (d.c.veg_type == "veg") & d.c.jain_friendly
    if diet == "veg":
        return d.c.veg_type == "veg"
    if diet == "eggetarian":
        return d.c.veg_type.in_(["veg", "egg"])
    return True


def fuse(rows):
    scores = {}
    for signal in ("lexical", "semantic"):
        ranking = sorted([x for x in rows if x[signal] > 0], key=lambda x: (-x[signal], x["id"]))
        for rank, row in enumerate(ranking, 1):
            key = row["id"]
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
    return scores


async def catalogue(db, p, f: Filters, group=False, rid=None, did=None, search=False):
    with span("semantic.search" if search else "catalogue") as stats:
        vector = None
        parsed = constraints(f.q if search else "")
        if parsed["max_price"] is not None:
            f.max_price = min(f.max_price, parsed["max_price"])
        if parsed["max_eta"] is not None:
            f.max_eta = min(f.max_eta, parsed["max_eta"])
        f.allergens = f.allergens + parsed["allergens"]
        terms = parsed["terms"] if search else f.q
        query = func.websearch_to_tsquery(literal_column("'simple'"), terms)
        if search and terms and cfg.embedding_provider == "catalogue":
            # Expand lexical matches with nearby dishes in the same MiniLM space.
            # Seed vectors carry no user data. Eligibility is checked on every result.
            seeds = (
                select(v.c.embedding)
                .join(d, d.c.id == v.c.dish_id)
                .where(v.c.model == embedding.version, d.c.document.op("@@")(query))
                .order_by(func.ts_rank_cd(d.c.document, query).desc(), d.c.id)
                .limit(12)
                .subquery()
            )
            center = await db.scalar(select(func.avg(seeds.c.embedding, type_=v.c.embedding.type)))
            if center is not None:
                vector = center
        elif (
            search
            and f.q
            and cfg.embedding_provider in ("gemini", "local")
            and await db.scalar(select(v.c.id).where(v.c.model == embedding.version).limit(1))
        ):
            started = time.perf_counter()
            try:
                vector = (await asyncio.wait_for(asyncio.to_thread(embedding.encode, [f.q], True), 4))[0]
            except Exception:
                stats["fallback"] = True
            finally:
                stats["embedding_ms"] = (time.perf_counter() - started) * 1000
        mode = "hybrid" if vector else "full_text" if f.q else "filters"
        stats.update(mode=mode, fallback=bool(search and f.q and not vector))
        rank = func.ts_rank_cd(d.c.document, query) if f.q else literal_column("0")
        sim = (
            case((v.c.model == embedding.version, 1 - v.c.embedding.cosine_distance(vector)), else_=0)
            if vector
            else literal_column("0")
        )
        q = select(
            *[c for c in d.c if c.name not in ("document", "created_at")],
            r.c.name.label("restaurant_name"),
            r.c.cuisine,
            r.c.city,
            r.c.lat,
            r.c.lng,
            r.c.is_open,
            r.c.rating.label("restaurant_rating"),
            r.c.open_hours,
            r.c.price_band,
            rank.label("lexical"),
            sim.label("semantic"),
        ).select_from(d.join(r))
        if vector:
            q = q.outerjoin(v, (v.c.dish_id == d.c.id) & (v.c.model == embedding.version))
        elif terms:
            q = q.where(d.c.document.op("@@")(query))
        q = q.where(dietary(parsed["diet"]), d.c.spice_level.between(f.min_spice, f.max_spice))
        if parsed["spice"] == "spicy":
            q = q.where(d.c.spice_level >= 4)
        if parsed["spice"] == "mild":
            q = q.where(d.c.spice_level <= 2)
        for city in [p.get("city"), f.city]:
            if city:
                q = q.where(r.c.city == city)
        if rid:
            q = q.where(r.c.id == rid)
        if did:
            q = q.where(d.c.id == did)
        for k, value in [
            (r.c.name, f.restaurant_name),
            (r.c.cuisine, f.cuisine),
            (d.c.name, f.dish_name),
        ]:
            if value:
                q = q.where(k.icontains(value, autoescape=True))
        for k, value in [
            (d.c.spice_level, f.spice_level),
            (r.c.is_open, f.is_open),
            (d.c.jain_friendly, f.jain_friendly),
            (d.c.veg_type == "egg", f.egg),
            (d.c.veg_type == "veg", f.vegetarian),
        ]:
            if value is not None:
                q = q.where(k == value)
        if search:
            q = q.where(r.c.is_open)
        q = q.where(
            dietary(p.get("diet")),
            dietary(f.diet),
            d.c.price.between(f.min_price * 100, f.max_price * 100),
            (r.c.rating if group else d.c.rating) >= f.min_rating,
        )
        blocked = list(set(p.get("allergens", []) + f.allergens))
        if blocked:
            q = q.where(~d.c.allergens.overlap(blocked))
        rows = []
        started = time.perf_counter()
        results = await db.execute(q)
        stats["sql_ms"] = (time.perf_counter() - started) * 1000
        for row in results.mappings():
            minutes = eta(row, p, row["prep_minutes"], cfg.delivery_kmh)
            if minutes <= f.max_eta:
                rows.append(dict(row) | {"eta": minutes, "price": row["price"] // 100})
        scores = fuse(rows)
        if terms or vector:
            rows = [x for x in rows if x["id"] in scores]
        for row in rows:
            row["score"] = scores.get(row["id"], 0)
            if terms:
                term = terms.casefold()
                if term in row["name"].casefold():
                    row["score"] += 0.04
                if term == row["cuisine"].casefold():
                    row["score"] += 0.02
            if f.sort == "relevance":
                if row["cuisine"] in p.get("preferred_cuisines", []):
                    row["score"] += 0.003
                if row["spice_level"] == p.get("spice_preference"):
                    row["score"] += 0.001
            del row["lexical"], row["semantic"]
        if group:
            groups = {}
            for x in rows:
                key = x["restaurant_id"]
                info = groups.setdefault(
                    key,
                    {
                        k: x[k]
                        for k in [
                            "city",
                            "cuisine",
                            "lat",
                            "lng",
                            "is_open",
                            "price_band",
                            "open_hours",
                            "score",
                            "eta",
                            "price",
                        ]
                    }
                    | {"id": key, "name": x["restaurant_name"], "rating": x["restaurant_rating"]},
                )
                for k in ["eta", "price"]:
                    info[k] = min(info[k], x[k])
                info["score"] = max(info["score"], x["score"])
            rows = list(groups.values())
        rows.sort(
            key=lambda x: (
                {"rating": -x["rating"], "relevance": -x["score"]}.get(f.sort, x.get(f.sort)),
                -x["rating"],
                x["eta"],
                x["id"],
            )
        )
        stats["hits"] = len(rows)
        if did:
            if not rows:
                raise HTTPException(404, "Dish unavailable")
            return rows[0]
        return dict(
            items=rows[(f.page - 1) * f.limit : f.page * f.limit],
            total=len(rows),
            page=f.page,
            mode=mode,
            limit=f.limit,
        )
