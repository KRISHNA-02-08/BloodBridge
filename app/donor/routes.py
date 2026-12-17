import uuid
from datetime import datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.database import db
from app.services.blood_bank_service import search_blood_banks
from app.services.matching_service import WHOLE_BLOOD_INTERVAL_DAYS, evaluate_donation_interval

donor_bp = Blueprint("donor", __name__, url_prefix="/donor")
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


def matching_requests(conn, profile):
    if (
        not profile
        or not profile["available"]
        or not profile["eligible"]
        or not profile["city"]
        or profile["blood_group"] not in BLOOD_GROUPS
    ):
        return []
    return conn.execute(
        "SELECT r.*,u.name FROM blood_requests r "
        "JOIN users u ON u.id=r.recipient_id "
        "WHERE r.status='pending' AND r.blood_group=? "
        "AND lower(trim(COALESCE(r.city,'')))=lower(trim(?)) "
        "ORDER BY r.priority='emergency' DESC,r.priority='urgent' DESC,r.created_at DESC",
        (profile["blood_group"], profile["city"]),
    ).fetchall()


@donor_bp.before_request
@login_required
def protect():
    if current_user.role == "admin":
        flash("The hospital admin account does not have donor access.", "danger")
        return redirect(url_for("admin.dashboard"))
    if current_user.role not in ("donor", "recipient"):
        flash("Your account does not have access to donor features.", "danger")
        return redirect(url_for("main.landing"))


@donor_bp.route("/")
@donor_bp.route("/dashboard")
def dashboard():
    with db.connect() as conn:
        profile = conn.execute("SELECT * FROM donors WHERE user_id=?", (current_user.id,)).fetchone()
        history = conn.execute("SELECT * FROM donations WHERE donor_id=? ORDER BY donation_date DESC LIMIT 10", (current_user.id,)).fetchall()
        requests = matching_requests(conn, profile)
        notifications = conn.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 5", (current_user.id,)).fetchall()
    interval_ok, days_since, days_remaining = evaluate_donation_interval(profile["last_donation"] if profile else None)
    eligibility_info = {
        "interval_ok": interval_ok,
        "days_since": days_since,
        "days_remaining": days_remaining,
        "interval_days": WHOLE_BLOOD_INTERVAL_DAYS,
        "progress_pct": 100 if interval_ok or days_since is None else min(100, round((days_since / WHOLE_BLOOD_INTERVAL_DAYS) * 100)),
    }
    nearby_banks = search_blood_banks(query=(profile["city"] if profile else ""))["blood_banks"][:3]
    scheduled_count = sum(1 for item in history if item["status"] == "scheduled")
    return render_template(
        "donor/dashboard.html",
        profile=profile,
        history=history,
        requests=requests,
        notifications=notifications,
        eligibility_info=eligibility_info,
        nearby_banks=nearby_banks,
        scheduled_count=scheduled_count,
    )


@donor_bp.route("/profile", methods=["GET", "POST"])
def profile():
    if request.method == "POST":
        blood_group = request.form.get("blood_group")
        phone = request.form.get("phone", "").strip()
        city = request.form.get("city", "").strip()
        available = 1 if request.form.get("available") == "on" else 0
        now = datetime.utcnow().isoformat()
        if blood_group not in BLOOD_GROUPS:
            flash("Select a valid blood group.", "danger")
            return redirect(url_for("donor.profile"))
        with db.connect() as conn:
            conn.execute("UPDATE users SET phone=?,address=? WHERE id=?", (phone, city, current_user.id))
            conn.execute("UPDATE donors SET blood_group=?,available=?,city=? WHERE user_id=?", (blood_group, available, city, current_user.id))
            conn.execute(
                "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
                (str(uuid.uuid4()), current_user.id, "DONOR_PROFILE_UPDATED", f"{blood_group}, available={bool(available)}", now),
            )
        flash("Profile updated.", "success")
        return redirect(url_for("donor.profile"))
    with db.connect() as conn:
        row = conn.execute(
            "SELECT u.name,u.email,u.phone,u.address,d.* FROM users u JOIN donors d ON d.user_id=u.id WHERE u.id=?",
            (current_user.id,),
        ).fetchone()
        history = conn.execute("SELECT * FROM donations WHERE donor_id=? ORDER BY donation_date DESC", (current_user.id,)).fetchall()
    return render_template("donor/profile.html", profile=row, history=history)


@donor_bp.route("/donate", methods=["GET", "POST"])
def donate():
    with db.connect() as conn:
        profile = conn.execute(
            "SELECT * FROM donors WHERE user_id=?",
            (current_user.id,),
        ).fetchone()

        if request.method == "POST":
            donation_date = request.form.get("donation_date", "").strip()
            now = datetime.utcnow()

            if not profile or not profile["available"] or not profile["eligible"]:
                flash("Your profile is not currently available and eligible for donation.", "danger")
            elif not donation_date:
                flash("Choose a donation date.", "danger")
            elif donation_date < now.date().isoformat():
                flash("Donation date cannot be in the past.", "danger")
            else:
                existing = conn.execute(
                    "SELECT id FROM donations WHERE donor_id=? AND donation_date=? AND status='scheduled'",
                    (current_user.id, donation_date),
                ).fetchone()
                if existing:
                    flash("You already have a donation appointment scheduled for this date.", "warning")
                else:
                    created_at = now.isoformat()
                    conn.execute(
                        "INSERT INTO donations(id,donor_id,blood_group,units,donation_date,status,created_at) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (
                            str(uuid.uuid4()),
                            current_user.id,
                            profile["blood_group"],
                            1,
                            donation_date,
                            "scheduled",
                            created_at,
                        ),
                    )
                    conn.execute(
                        "INSERT INTO notifications(id,user_id,title,message,channel,is_read,created_at) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (
                            str(uuid.uuid4()),
                            current_user.id,
                            "Donation appointment scheduled",
                            f"Your blood donation is scheduled for {donation_date}.",
                            "in_app",
                            0,
                            created_at,
                        ),
                    )
                    conn.execute(
                        "INSERT INTO audit_logs(id,user_id,action,details,created_at) "
                        "VALUES(?,?,?,?,?)",
                        (
                            str(uuid.uuid4()),
                            current_user.id,
                            "DONATION_APPOINTMENT_SCHEDULED",
                            f"{profile['blood_group']} on {donation_date}",
                            created_at,
                        ),
                    )
                    flash("Blood donation appointment scheduled.", "success")
                    return redirect(url_for("donor.donate"))

        history = conn.execute(
            "SELECT * FROM donations WHERE donor_id=? ORDER BY donation_date DESC",
            (current_user.id,),
        ).fetchall()

    return render_template(
        "donor/donate.html",
        profile=profile,
        history=history,
        today=datetime.utcnow().date().isoformat(),
    )


@donor_bp.route("/requests")
def nearby_requests():
    with db.connect() as conn:
        profile = conn.execute("SELECT * FROM donors WHERE user_id=?", (current_user.id,)).fetchone()
        rows = matching_requests(conn, profile)
    return render_template("donor/requests.html", profile=profile, requests=rows)


@donor_bp.route("/requests/<request_id>/respond", methods=["POST"])
def respond(request_id):
    now = datetime.utcnow().isoformat()
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM blood_requests WHERE id=?", (request_id,)).fetchone()
        if not row:
            flash("Request not found.", "danger")
        elif row["status"] != "pending":
            flash("This request is no longer accepting donor responses.", "warning")
        else:
            profile = conn.execute("SELECT * FROM donors WHERE user_id=?", (current_user.id,)).fetchone()
            if not profile or not profile["available"] or not profile["eligible"]:
                flash("Your profile is not currently available and eligible for donation.", "danger")
            elif profile["blood_group"] != row["blood_group"]:
                flash("Your blood group does not match this request.", "danger")
            elif (profile["city"] or "").strip().casefold() != (row["city"] or "").strip().casefold():
                flash("Your registered city does not match this request.", "danger")
            else:
                conn.execute(
                    "INSERT INTO notifications(id,user_id,title,message,channel,is_read,created_at) VALUES(?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), row["recipient_id"], "A donor responded", f"Donor {current_user.name} may be able to help. Contact requires administrative confirmation.", "in_app", 0, now),
                )
                conn.execute(
                    "INSERT INTO notifications(id,user_id,title,message,channel,is_read,created_at) VALUES(?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), current_user.id, "Response recorded", "Your response is recorded. Please wait for medical and bank confirmation.", "in_app", 0, now),
                )
                conn.execute(
                    "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
                    (str(uuid.uuid4()), current_user.id, "DONOR_REQUEST_RESPONSE", f"Request: {request_id}", now),
                )
                flash("Response recorded. Final eligibility and matching require staff verification.", "success")
    return redirect(url_for("donor.nearby_requests"))
