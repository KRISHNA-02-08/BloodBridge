"""Nearby blood-bank directory and distance calculation service (OpenStreetMap / Leaflet)."""

import math

# Clearly labeled sample directory for demonstration & local testing without external hospital APIs.
DEMO_BLOOD_BANKS = [
    {
        "id": "bb-hyd-1",
        "name": "Nizam Institute Blood Center (Demo)",
        "city": "Hyderabad",
        "pincode": "500082",
        "address": "Punjagutta Rd, Hyderabad, Telangana",
        "phone": "+91 40 2348 9000 (Demo)",
        "hours": "24/7 Emergency & Component Lab",
        "lat": 17.4239,
        "lng": 78.4528,
        "services": ["Whole Blood", "Platelets", "Plasma", "24/7 Emergency"],
    },
    {
        "id": "bb-hyd-2",
        "name": "Red Cross Regional Blood Bank (Demo)",
        "city": "Hyderabad",
        "pincode": "500029",
        "address": "Vidyanagar, Hyderabad, Telangana",
        "phone": "+91 40 2763 3087 (Demo)",
        "hours": "08:00 – 20:00 Daily",
        "lat": 17.4021,
        "lng": 78.5105,
        "services": ["Whole Blood", "Apheresis", "Donor Screening"],
    },
    {
        "id": "bb-blr-1",
        "name": "Bengaluru Central Blood Services (Demo)",
        "city": "Bengaluru",
        "pincode": "560001",
        "address": "Residency Rd, Bengaluru, Karnataka",
        "phone": "+91 80 2221 4000 (Demo)",
        "hours": "24/7 Trauma & Component Support",
        "lat": 12.9716,
        "lng": 77.5946,
        "services": ["Whole Blood", "Platelets", "Rare Group Registry"],
    },
    {
        "id": "bb-mum-1",
        "name": "Mumbai Metro Blood Center (Demo)",
        "city": "Mumbai",
        "pincode": "400012",
        "address": "Parel East, Mumbai, Maharashtra",
        "phone": "+91 22 2413 5000 (Demo)",
        "hours": "24/7 Hospital Coordination",
        "lat": 19.0022,
        "lng": 72.8417,
        "services": ["Whole Blood", "Plasma", "NAT Testing"],
    },
    {
        "id": "bb-del-1",
        "name": "Delhi Care Blood Hub (Demo)",
        "city": "Delhi",
        "pincode": "110029",
        "address": "Ansari Nagar, New Delhi",
        "phone": "+91 11 2658 8500 (Demo)",
        "hours": "24/7 Emergency Blood Bank",
        "lat": 28.5672,
        "lng": 77.2100,
        "services": ["Whole Blood", "Platelets", "24/7 Emergency"],
    },
    {
        "id": "bb-che-1",
        "name": "Chennai Coastal Blood Bank (Demo)",
        "city": "Chennai",
        "pincode": "600006",
        "address": "Greams Rd, Chennai, Tamil Nadu",
        "phone": "+91 44 2829 3333 (Demo)",
        "hours": "24/7 Component Center",
        "lat": 13.0632,
        "lng": 80.2518,
        "services": ["Whole Blood", "Platelets", "Cryoprecipitate"],
    },
]

CITY_CENTROIDS = {
    "hyderabad": (17.3850, 78.4867),
    "demo city": (17.3850, 78.4867),
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "chennai": (13.0827, 80.2707),
}


def haversine_km(lat1, lng1, lat2, lng2):
    radius = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lng = math.radians(lng2 - lng1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lng / 2) ** 2
    )
    return round(radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 1)


def search_blood_banks(query="", service=""):
    """Filter demo blood banks by city, PIN code, or service, computing distance when a reference city matches."""
    q = (query or "").strip().casefold()
    svc = (service or "").strip().casefold()

    ref_coords = None
    if q in CITY_CENTROIDS:
        ref_coords = CITY_CENTROIDS[q]
    else:
        for city_key, coords in CITY_CENTROIDS.items():
            if city_key in q:
                ref_coords = coords
                break

    results = []
    for bank in DEMO_BLOOD_BANKS:
        if q:
            haystack = f"{bank['name']} {bank['city']} {bank['pincode']} {bank['address']}".casefold()
            if q not in haystack and not ref_coords:
                continue
        if svc and not any(svc in s.casefold() for s in bank["services"]):
            continue

        entry = dict(bank)
        if ref_coords:
            entry["distance_km"] = haversine_km(ref_coords[0], ref_coords[1], bank["lat"], bank["lng"])
        else:
            entry["distance_km"] = None
        results.append(entry)

    if ref_coords:
        results.sort(key=lambda b: b["distance_km"] if b["distance_km"] is not None else 9999)
    return {
        "is_demo_directory": True,
        "notice": "Sample directory for demonstration. Verify live blood availability and hours directly with the blood bank.",
        "blood_banks": results,
    }
