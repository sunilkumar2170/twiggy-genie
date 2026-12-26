"""Ground extraction in the supplied menu names. No descriptions or evaluation data."""

import json
import re
from functools import lru_cache

from app.core.config import ROOT
from app.search.constraints import constraints


def names(file, key):
    return {
        x[key].lower().split(" (")[0] for x in json.loads((ROOT.parent / "dataset" / file).read_bytes())
    }


DISHES = names("dishes.json", "name")
CUISINES = names("restaurants.json", "cuisine")
TERMS = (
    DISHES
    | set(
        "dosa paneer curry chicken prawn biryani salad rice egg noodles thali idli roti vada fish paratha chaat sambar upma brownie khichdi".split()
    )
    | {"fried rice", "chicken biryani", "hakka noodles"}
)
MEALS = {
    "breakfast": ("idli", "dosa", "upma", "paratha", "vada"),
    "lunch": ("thali", "rice", "biryani", "salad", "khichdi"),
    "snack": ("puri", "chaat", "pav", "dabeli", "vada"),
    "dinner": ("biryani", "dal", "dosa", "thali", "rice", "paneer"),
}


@lru_cache
def vocabulary():
    return (
        set(" ".join(TERMS | CUISINES).split())
        | set(MEALS)
        | {
            "fastest",
            "quick",
            "fast",
            "soon",
            "cheap",
            "affordable",
            "economical",
            "cheapest",
            "budget",
            "best",
            "top",
            "rated",
            "quickest",
            "sasta",
            "jaldi",
            "dessert",
            "spicy",
            "mild",
            "sweet",
            "sweets",
            "light",
            "food",
            "veggie",
            "snacks",
            "biryani",
            "biryanis",
        }
    )


def grounded(text, model):
    q = re.sub(r"\bbiryanis\b", "biryani", text.lower())
    parsed = constraints(q)
    q = re.sub(r"\b(?:no|without|avoid|allergic to)\s+\w+\b", "", q)
    # A restaurant's name can contain a dish it does not serve.
    place = re.search(r"\bfrom (?:the )?([a-z][a-z &'-]{1,48}?\s+\d{1,3})\b", q)
    if place:
        q = q[: place.start()] + " " + q[place.end() :]

    def match(items):
        return next(
            (
                n
                for n in sorted(items, key=lambda x: (-len(x), x))
                if re.search(rf"\b{re.escape(n)}\b", q)
            ),
            "",
        )

    dish = match(TERMS)
    cuisine = match(CUISINES - {"biryani"})
    if re.search(r"\b(?:desserts?|sweets?|mithai)\b", q):
        cuisine = "desserts"
    if not dish:
        candidate = model.get("dish_name", "").lower()
        if candidate in TERMS and set(candidate.split()) <= set(q.split()):
            dish = candidate
    if not cuisine and not dish:
        suggested = model.get("cuisine", "").lower()
        if suggested in CUISINES and suggested in q:
            cuisine = suggested
    f = dict(
        is_open=True,
        limit=8,
        dish_name=dish,
        cuisine=cuisine,
        restaurant_name=place[1] if place else "",
        diet=parsed["diet"],
        allergens=parsed["allergens"],
        max_eta=parsed["max_eta"] if parsed["max_eta"] is not None else 1440,
        max_price=parsed["max_price"] if parsed["max_price"] is not None else 1000000,
    )
    if parsed["spice"] == "spicy":
        f["min_spice"] = 4
    if parsed["spice"] == "mild":
        f["max_spice"] = 2
    rating = re.search(r"\b(?:rating|rated)\s*(?:above|at least)?\s*([0-5](?:\.\d+)?)", q)
    if rating:
        f["min_rating"] = float(rating[1])
    f["sort"] = model.get("sort", "relevance")
    if re.search(r"\b(?:cheaper|sasta|cheap|cheapest|economical)\b", q):
        f["sort"] = "price"
    if re.search(r"\b(?:fastest|quick|quickest|jaldi)\b", q):
        f["sort"] = "eta"
    return f


def spoken_text(text):
    """Normalize a small Hindi speech vocabulary. Approval stays button or typed only."""
    replacements = {
        "मेरा ऑर्डर कहां है": "mera order kaha hai",
        "मेरा ऑर्डर कहाँ है": "mera order kaha hai",
        "ऑर्डर कैंसल कर दो": "order cancel kar do",
        "इसको दो कर दो": "isko do kar do",
        "के अंदर": "ke andar",
        "के अन्दर": "ke andar",
        "रुपये": "rupees",
        "रुपए": "rupees",
        "मुझे": "mujhe",
        "तीखा": "spicy",
        "शाकाहारी": "vegetarian",
        "वेज": "veg",
        "खाना": "khana",
        "चाहिए": "chahiye",
        "मूंगफली": "peanuts",
        "नहीं": "nahi",
        "पनीर": "paneer",
        "डोसा": "dosa",
        "बिरयानी": "biryani",
        "मसाला": "masala",
        "चिकन": "chicken",
        "हटा दो": "hata do",
        "और": "aur",
        "ऐड कर दो": "add kar do",
        "स्पाइसी": "spicy",
        "जैन": "jain",
        "कम तीखा": "mild",
    }
    for word in sorted(replacements, key=len, reverse=True):
        text = text.replace(word, replacements[word])
    return text.translate(str.maketrans("०१२३४५६७८९", "0123456789")).strip("।")
