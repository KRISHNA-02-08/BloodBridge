"""AI demand forecasting, shortage analysis, and analytics service."""

from datetime import date, datetime, timedelta

BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
LOW_STOCK_THRESHOLD = 5

# Baseline seasonal/clinical demand weights used when historical telemetry is limited (Demo Forecast Model)
DEMO_BASELINE_DEMAND = {
    "O+": 14,
    "A+": 11,
    "B+": 9,
    "O-": 7,
    "AB+": 5,
    "A-": 4,
    "B-": 4,
    "AB-": 3,
}


def summarize_inventory(conn):
    """Return per-group inventory breakdown, never counting expired or reserved units as available."""
    today = date.today().isoformat()
    rows = conn.execute("SELECT * FROM inventory ORDER BY blood_group").fetchall()
    by_group = {row["blood_group"]: dict(row) for row in rows}

    summary = []
    totals = {"available": 0, "reserved": 0, "expired": 0, "low_stock": 0}
    for group in BLOOD_GROUPS:
        row = by_group.get(group, {})
        raw_units = int(row.get("units") or 0)
        reserved = max(0, min(raw_units, int(row.get("reserved_units") or 0)))
        expiry_date = row.get("expiry_date") or ""
        is_expired = bool(expiry_date and expiry_date < today)

        if is_expired:
            expired_units = raw_units
            available_units = 0
            reserved_units = 0
        else:
            expired_units = 0
            reserved_units = reserved
            available_units = max(0, raw_units - reserved_units)

        low_stock = available_units < LOW_STOCK_THRESHOLD
        totals["available"] += available_units
        totals["reserved"] += reserved_units
        totals["expired"] += expired_units
        if low_stock:
            totals["low_stock"] += 1

        summary.append({
            "id": row.get("id", ""),
            "blood_group": group,
            "raw_units": raw_units,
            "available_units": available_units,
            "reserved_units": reserved_units,
            "expired_units": expired_units,
            "collection_date": row.get("collection_date") or "-",
            "expiry_date": expiry_date or "-",
            "updated_at": row.get("updated_at") or "",
            "is_expired": is_expired,
            "low_stock": low_stock,
        })
    return summary, totals


def forecast_demand(conn):
    """Generate 7-day demand & shortage forecast. Clearly labeled as a demo forecast model."""
    summary, _ = summarize_inventory(conn)
    avail_map = {item["blood_group"]: item["available_units"] for item in summary}

    req_rows = conn.execute(
        "SELECT blood_group, COALESCE(SUM(units), 0) AS requested_units "
        "FROM blood_requests WHERE status IN ('pending', 'approved') "
        "GROUP BY blood_group"
    ).fetchall()
    active_demand = {row["blood_group"]: int(row["requested_units"] or 0) for row in req_rows}

    forecasts = []
    for group in BLOOD_GROUPS:
        available = avail_map.get(group, 0)
        observed = active_demand.get(group, 0)
        baseline = DEMO_BASELINE_DEMAND.get(group, 5)
        projected_7d = max(observed, round(baseline * 0.7 + observed * 1.2))
        gap = projected_7d - available

        if available == 0 or gap >= 4:
            risk = "Critical"
        elif gap > 0 or available < LOW_STOCK_THRESHOLD:
            risk = "Elevated"
        else:
            risk = "Stable"

        forecasts.append({
            "blood_group": group,
            "available": available,
            "active_demand": observed,
            "projected_7d_demand": projected_7d,
            "shortage_risk": risk,
            "recommended_collection": max(0, gap + 3),
        })

    return {
        "is_demo_model": True,
        "model_label": "Demo Forecast Model (combines live inventory/requests with baseline clinical demand weights)",
        "forecasts": forecasts,
    }


def build_analytics_payload(conn):
    """Build weekly/monthly analytics for Chart.js dashboards."""
    summary, totals = summarize_inventory(conn)
    monthly_rows = conn.execute(
        "SELECT substr(donation_date, 1, 7) AS month, COUNT(*) AS donations, COALESCE(SUM(units), 0) AS units "
        "FROM donations GROUP BY substr(donation_date, 1, 7) ORDER BY month DESC LIMIT 6"
    ).fetchall()
    monthly_rows = list(reversed(monthly_rows))

    if not monthly_rows:
        today = datetime.utcnow()
        monthly_labels = [(today - timedelta(days=30 * i)).strftime("%Y-%m") for i in range(5, -1, -1)]
        monthly_values = [0, 0, 0, 0, 0, 0]
    else:
        monthly_labels = [r["month"] for r in monthly_rows]
        monthly_values = [int(r["units"] or 0) for r in monthly_rows]

    forecast = forecast_demand(conn)
    return {
        "inventory": {
            "labels": [item["blood_group"] for item in summary],
            "available": [item["available_units"] for item in summary],
            "reserved": [item["reserved_units"] for item in summary],
            "expired": [item["expired_units"] for item in summary],
        },
        "totals": totals,
        "monthly_donations": {
            "labels": monthly_labels,
            "values": monthly_values,
        },
        "forecast": forecast,
    }
