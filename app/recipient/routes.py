import uuid
from datetime import datetime

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.database import db
from app.security import rate_limit, sanitize_text
from app.services.ai_service import summarize_inventory
from app.services.blood_bank_service import search_blood_banks
from app.services.matching_service import MEDICAL_DISCLAIMER, find_compatible_donors

recipient_bp = Blueprint("recipient", __name__, url_prefix="/recipient")
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
PRIORITIES = ("normal", "urgent", "emergency")


@recipient_bp.before_request
@login_required
def protect():
    if current_user.role not in ("admin", "donor", "recipient"):
        flash("Your account does not have access to recipient features.", "danger")
        return redirect(url_for("main.landing"))


@recipient_bp.route("/")
@recipient_bp.route("/dashboard")
def dashboard():
    with db.connect() as conn:
        history = conn.execute(
            "SELECT * FROM blood_requests WHERE recipient_id=? ORDER BY created_at DESC LIMIT 8",
            (current_user.id,),
        ).fetchall()
        inventory = conn.execute("SELECT * FROM inventory ORDER BY blood_group").fetchall()
        inventory_summary, totals = summarize_inventory(conn)
        notifications = conn.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 5",
            (current_user.id,),
        ).fetchall()
        latest_req = history[0] if history else None
        smart_matches = (
            find_compatible_donors(conn, latest_req["blood_group"], latest_req["city"], include_compatible=True)[:4]
            if latest_req else []
        )
    city_hint = latest_req["city"] if latest_req else (current_user.address or "")
    nearby_banks = search_blood_banks(query=city_hint)["blood_banks"][:3]
    return render_template(
        "recipient/dashboard.html",
        history=history,
        inventory=inventory,
        inventory_summary=inventory_summary,
        totals=totals,
        notifications=notifications,
        smart_matches=smart_matches,
        nearby_banks=nearby_banks,
        medical_disclaimer=MEDICAL_DISCLAIMER,
    )


@recipient_bp.route("/requests", methods=["GET", "POST"])
@rate_limit(max_requests=20, window_seconds=60, scope="recipient_requests")
def requests():
    if request.method == "POST":
        blood_group = request.form.get("blood_group")
        try:
            units = int(request.form.get("units", "1"))
        except (TypeError, ValueError):
            units = 0
        city = sanitize_text(request.form.get("city", ""), max_length=100)
        hospital = sanitize_text(request.form.get("hospital", ""), max_length=140)
        priority = request.form.get("priority", "normal")
        reason = sanitize_text(request.form.get("reason", ""), max_length=400)
        now = datetime.utcnow().isoformat()
        if blood_group not in BLOOD_GROUPS:
            flash("Select a valid blood group.", "danger")
        elif units < 1 or units > 20:
            flash("Units must be between 1 and 20.", "danger")
        elif not city:
            flash("City is required to match nearby donors.", "danger")
        elif not hospital:
            flash("Hospital is required.", "danger")
        elif priority not in PRIORITIES:
            flash("Select a valid request priority.", "danger")
        else:
            rid = str(uuid.uuid4())
            with db.connect() as conn:
                conn.execute(
                    "INSERT INTO blood_requests(id,recipient_id,blood_group,units,city,hospital,priority,reason,status,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (rid, current_user.id, blood_group, units, city, hospital, priority, reason, "pending", now, now),
                )
                conn.execute(
                    "INSERT INTO notifications(id,user_id,title,message,channel,is_read,created_at) VALUES(?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), current_user.id, "Request submitted", f"Your {blood_group} blood request is pending review.", "in_app", 0, now),
                )
                matching_donors = conn.execute(
                    "SELECT d.user_id FROM donors d JOIN users donor_user ON donor_user.id=d.user_id "
                    "WHERE d.available=1 AND d.eligible=1 AND d.blood_group=? "
                    "AND lower(trim(COALESCE(d.city,'')))=lower(trim(?)) "
                    "AND d.user_id<>? AND donor_user.role IN ('donor','recipient')",
                    (blood_group, city, current_user.id),
                ).fetchall()
                for donor in matching_donors:
                    conn.execute(
                        "INSERT INTO notifications(id,user_id,title,message,channel,is_read,created_at) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (
                            str(uuid.uuid4()),
                            donor["user_id"],
                            "Nearby blood request",
                            f"A new {blood_group} blood request is available in {city}. Open Donation Requests to review.",
                            "in_app",
                            0,
                            now,
                        ),
                    )
                conn.execute(
                    "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
                    (str(uuid.uuid4()), current_user.id, "BLOOD_REQUEST_CREATED", f"{rid}: {blood_group}, {units} units", now),
                )
            flash("Blood request submitted successfully.", "success")
            return redirect(url_for("recipient.requests"))
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM blood_requests WHERE recipient_id=? ORDER BY created_at DESC", (current_user.id,)).fetchall()
        inventory = conn.execute("SELECT * FROM inventory ORDER BY blood_group").fetchall()
        inventory_summary, _ = summarize_inventory(conn)
    return render_template("recipient/requests.html", requests=rows, inventory=inventory, inventory_summary=inventory_summary)


@recipient_bp.route("/search")
@rate_limit(max_requests=30, window_seconds=60, scope="recipient_search")
def search():
    blood_group = sanitize_text(request.args.get("blood_group", ""), max_length=10)
    city = sanitize_text(request.args.get("city", ""), max_length=100)
    include_compatible = request.args.get("compatible", "1") != "0"
    results = []
    if blood_group:
        with db.connect() as conn:
            results = find_compatible_donors(conn, blood_group, city=city, include_compatible=include_compatible)[:50]
    return render_template(
        "recipient/search.html",
        results=results,
        blood_group=blood_group,
        city=city,
        include_compatible=include_compatible,
        medical_disclaimer=MEDICAL_DISCLAIMER,
    )


@recipient_bp.route("/api/matches")
@rate_limit(max_requests=25, window_seconds=60, scope="recipient_api_matches")
def api_matches():
    blood_group = sanitize_text(request.args.get("blood_group", "Any"), max_length=10)
    city = sanitize_text(request.args.get("city", ""), max_length=100)
    try:
        limit = min(50, max(1, int(request.args.get("limit", "20"))))
    except (TypeError, ValueError):
        limit = 20
    with db.connect() as conn:
        matches = find_compatible_donors(conn, blood_group, city=city, include_compatible=True)[:limit]
    safe_matches = [
        {
            "blood_group": m["blood_group"],
            "city": m["city"],
            "score": m["score"],
            "interval_ok": m["interval_ok"],
            "reasons": m["reasons"],
        }
        for m in matches
    ]
    return jsonify({"matches": safe_matches, "count": len(safe_matches), "disclaimer": MEDICAL_DISCLAIMER})
