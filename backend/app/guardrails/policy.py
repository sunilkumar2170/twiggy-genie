import re

from fastapi import HTTPException

from app.core.tracing import span

ALIASES = {
    "mungfali": "peanut",
    "moongfali": "peanut",
    "badam": "tree_nut",
    "kaju": "tree_nut",
    "paneer": "dairy",
    "doodh": "dairy",
    "anda": "egg",
    "crab": "shellfish",
    "milk": "dairy",
    "cheese": "dairy",
    "lactose": "dairy",
    "groundnut": "peanut",
    "moongphali": "peanut",
    "wheat": "gluten",
    "almond": "tree_nut",
    "cashew": "tree_nut",
    "walnut": "tree_nut",
    "pistachio": "tree_nut",
    "hazelnut": "tree_nut",
    "soya": "soy",
    "shrimp": "shellfish",
    "prawn": "shellfish",
}
KNOWN = {"dairy", "egg", "soy", "tree_nut", "gluten", "shellfish", "peanut"}


def normalize(values):
    result = set()
    for x in values:
        key = re.sub(r"[ _-]+", "_", x.strip().lower()).removesuffix("s")
        if key == "nut":
            result.update(["tree_nut", "peanut"])
            continue
        key = ALIASES.get(key, key)
        if key not in KNOWN:
            raise ValueError("Unsupported allergen")
        result.add(key)
    return sorted(result)


def permits(d, diet, allergens):
    return (
        diet == "nonveg"
        or d["veg_type"] == "veg"
        and (diet != "jain" or d["jain_friendly"])
        or diet == "eggetarian"
        and d["veg_type"] == "egg"
    ) and not set(allergens).intersection(d["allergens"])


def enforce(d, p):
    with span("guardrail") as stats:
        stats["decision"] = "eligibility"
        stats["allowed"] = False
        if not d["is_open"]:
            raise HTTPException(409, "Restaurant is closed")
        if d["city"] != p["city"]:
            raise HTTPException(409, "Outside delivery city")
        if not permits(d, p["diet"], p["allergens"]):
            raise HTTPException(409, "Diet or allergen conflict")
        stats["allowed"] = True


def approvals(total, budget, explicit):
    with span("guardrail") as stats:
        stats.update(
            decision="budget", over_budget=budget is not None and total > budget, high_value=total > 2000
        )
        stats["allowed"] = explicit is None or total <= explicit
        if not stats["allowed"]:
            raise HTTPException(409, "Explicit budget exceeded")
        return {"over_budget": budget is not None and total > budget, "high_value": total > 2000}
