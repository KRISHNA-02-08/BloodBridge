"""Smart donor matching service using ABO/Rh compatibility, location, and eligibility rules."""

from datetime import datetime, date

# Recipient blood group -> compatible donor blood groups (RBC compatibility)
COMPATIBLE_DONOR_GROUPS = {
    "O-": ("O-",),
    "O+": ("O-", "O+"),
    "A-": ("O-", "A-"),
    "A+": ("O-", "O+", "A-", "A+"),
    "B-": ("O-", "B-"),
    "B+": ("O-", "O+", "B-", "B+"),
    "AB-": ("O-", "A-", "B-", "AB-"),
    "AB+": ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"),
}

WHOLE_BLOOD_INTERVAL_DAYS = 56
MEDICAL_DISCLAIMER = (
    "Algorithmic matches are decision-support only and do not constitute medical approval. "
    "Final compatibility, cross-matching, donor eligibility, and release decisions must be made "
    "by qualified blood-bank professionals."
)


def parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def evaluate_donation_interval(last_donation_str, reference_date=None):
    """Return (interval_ok, days_since_last, days_remaining)."""
    last_date = parse_date(last_donation_str)
    if not last_date:
        return True, None, 0
    today = reference_date or date.today()
    days_since = (today - last_date).days
    if days_since >= WHOLE_BLOOD_INTERVAL_DAYS:
        return True, days_since, 0
    return False, days_since, max(0, WHOLE_BLOOD_INTERVAL_DAYS - days_since)


def find_compatible_donors(conn, blood_group, city="", include_compatible=True):
    """Return ranked compatible donors with match explanations."""
    if blood_group == "Any":
        allowed_groups = ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+")
    elif include_compatible and blood_group in COMPATIBLE_DONOR_GROUPS:
        allowed_groups = COMPATIBLE_DONOR_GROUPS[blood_group]
    else:
        allowed_groups = (blood_group,)

    placeholders = ",".join("?" for _ in allowed_groups)
    rows = conn.execute(
        f"SELECT u.id, u.name, u.email, u.phone, d.blood_group, d.available, d.eligible, "
        f"d.last_donation, d.city "
        f"FROM users u JOIN donors d ON d.user_id = u.id "
        f"WHERE d.available = 1 AND d.eligible = 1 AND d.blood_group IN ({placeholders}) "
        f"ORDER BY u.name",
        allowed_groups,
    ).fetchall()

    city_norm = (city or "").strip().casefold()
    matches = []
    for row in rows:
        donor_city = (row["city"] or "").strip()
        donor_city_norm = donor_city.casefold()
        interval_ok, days_since, days_remaining = evaluate_donation_interval(row["last_donation"])

        if city_norm and city_norm not in donor_city_norm and donor_city_norm not in city_norm:
            continue

        score = 50
        reasons = []
        if blood_group != "Any" and row["blood_group"] == blood_group:
            score += 25
            reasons.append(f"Exact blood group match ({row['blood_group']})")
        elif blood_group != "Any":
            score += 15
            reasons.append(f"ABO/Rh compatible donor ({row['blood_group']} for {blood_group})")
        else:
            reasons.append(f"Blood group {row['blood_group']}")

        if city_norm and donor_city_norm == city_norm:
            score += 15
            reasons.append(f"Same city ({donor_city})")
        elif donor_city:
            reasons.append(f"Location: {donor_city}")

        if interval_ok:
            score += 10
            if days_since is None:
                reasons.append("No recent donation recorded")
            else:
                reasons.append(f"{days_since} days since last donation (≥ {WHOLE_BLOOD_INTERVAL_DAYS}d)")
        else:
            score -= 20
            reasons.append(f"Recent donation ({days_remaining}d remaining before standard interval)")

        matches.append({
            "id": row["id"],
            "name": row["name"],
            "email": row["email"],
            "phone": row["phone"],
            "blood_group": row["blood_group"],
            "available": row["available"],
            "eligible": row["eligible"],
            "last_donation": row["last_donation"],
            "city": donor_city,
            "score": max(0, min(100, score)),
            "interval_ok": interval_ok,
            "reasons": reasons,
        })

    matches.sort(key=lambda m: (-m["score"], m["name"]))
    return matches
