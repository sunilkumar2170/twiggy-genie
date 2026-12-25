from math import asin, ceil, cos, radians, sin, sqrt

CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Delhi": (28.6139, 77.209),
    "Mumbai": (19.076, 72.8777),
    "Pune": (18.5204, 73.8567),
    "Hyderabad": (17.385, 78.4867),
}


def eta(r, p, prep, speed):
    lat, lng = (
        CENTRES[r["city"]]
        if p.get("lat") is None or p.get("city") != r["city"]
        else (p["lat"], p["lng"])
    )
    a, b, x, y = map(radians, (lat, lng, r["lat"], r["lng"]))
    h = sin((x - a) / 2) ** 2 + cos(a) * cos(x) * sin((y - b) / 2) ** 2
    return prep + ceil(2 * 6371 * asin(sqrt(min(1, h))) * 60 / speed)
