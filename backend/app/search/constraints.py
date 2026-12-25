"""Conservative keyword shortcuts. Structured profile restrictions still apply."""

import re

from app.guardrails.policy import ALIASES, KNOWN, normalize


def constraints(text):
    text = text.casefold().replace("nahi", "without").replace("mat daalo", "without")
    text = re.sub(
        r"(?:₹|rs\.?|inr)?\s*(\d+)\s*(?:rupees?|rupaye|₹)?\s*ke (?:andar|neeche)", r"under \1", text
    )
    text = re.sub(r"\b(kam teekha|less spicy|not spicy)\b", "mild", text)
    text = re.sub(r"\b(teekha|tikha)\b", "spicy", text)
    price = re.search(
        r"(?:under|below|within|budget(?: of| is| to)?|less than|max(?:imum)?|up to|cheaper than)\s*(?:₹|rs\.?|inr)?\s*(\d{1,7})\b(?!\s*min)",
        text,
    )
    minutes = re.search(r"(\d{1,4})\s*min", text)
    allergens = set()
    for name in sorted(KNOWN | set(ALIASES) | {"nut"}, key=len, reverse=True):
        pattern = name.replace("_", r"[ _-]")
        if re.search(rf"\b{pattern}s?\b", text) and (
            re.search(r"\b(no|avoid|without|allerg\w*|free)\b", text)
            or re.search(rf"\b{pattern}s?[- ]free", text)
        ):
            allergens.update(normalize([name]))
    diet = "veg" if re.search(r"\bno (?:meat|non[- ]?veg)\b", text) else None
    clean = re.sub(r"\bnon[- ]?veg(?:etarian)?\b", "", text)
    if re.search(r"\bjain\b", clean):
        diet = "jain"
    elif re.search(r"\bveg(?:etarian)?\b", clean):
        diet = "veg"
    elif re.search(r"\beggetarian\b", clean):
        diet = "eggetarian"
    spice = (
        "mild"
        if re.search(r"\bmild\b|not spicy", text)
        else "spicy"
        if re.search(r"\bspicy\b", text)
        else None
    )
    words = re.findall(r"[a-z]+", clean)
    terms = [
        w
        for w in words
        if w
        not in set(
            "order me i am something food that arrives in within under below rs inr max minutes min and a an the for no please vegetarian veg jain eggetarian have allergic to without my want light lunch dinner breakfast kuch sasta khana chahiye aur affordable".split()
        )
        and w.removesuffix("s") not in KNOWN | set(ALIASES)
    ]
    return dict(
        max_price=int(price[1]) if price else None,
        max_eta=int(minutes[1]) if minutes else None,
        diet=diet,
        allergens=sorted(allergens),
        spice=spice,
        terms=" ".join(terms) or spice or "",
    )
