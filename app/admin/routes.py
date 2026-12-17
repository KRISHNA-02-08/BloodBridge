import csv
import io
import uuid
from datetime import datetime, timedelta

from flask import Blueprint, Response, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.database import db
from app.services.ai_service import build_analytics_payload, forecast_demand, summarize_inventory

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


def admin_required():
    return current_user.is_authenticated and current_user.role == "admin"


@admin_bp.before_request
@login_required
def protect():
    if not admin_required():
        flash("You do not have permission to access this area.", "danger")
        return redirect(url_for("main.landing"))


@admin_bp.route("/")
@admin_bp.route("/dashboard")
def dashboard():
    with db.connect() as conn:
        inventory_summary, totals = summarize_inventory(conn)
        forecast = forecast_demand(conn)
        analytics = build_analytics_payload(conn)
        stats = {
            "donors": conn.execute("SELECT COUNT(*) FROM users WHERE role='donor'").fetchone()[0],
            "recipients": conn.execute("SELECT COUNT(*) FROM users WHERE role='recipient'").fetchone()[0],
            "units": totals["available"],
            "reserved": totals["reserved"],
            "expired": totals["expired"],
            "pending": conn.execute("SELECT COUNT(*) FROM blood_requests WHERE status='pending'").fetchone()[0],
            "emergency": conn.execute("SELECT COUNT(*) FROM blood_requests WHERE priority='emergency' AND status IN ('pending','approved')").fetchone()[0],
        }
        inventory = conn.execute("SELECT * FROM inventory ORDER BY blood_group").fetchall()
        requests = conn.execute(
            "SELECT r.*, u.name FROM blood_requests r JOIN users u ON u.id=r.recipient_id ORDER BY r.created_at DESC LIMIT 8"
        ).fetchall()
        audit_logs = conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 8").fetchall()
        notifications = conn.execute(
            "SELECT * FROM notifications ORDER BY created_at DESC LIMIT 6"
        ).fetchall()
    chart_data = {
        "labels": [item["blood_group"] for item in inventory_summary],
        "values": [item["available_units"] for item in inventory_summary],
    }
    return render_template(
        "admin/dashboard.html",
        stats=stats,
        inventory=inventory,
        inventory_summary=inventory_summary,
        totals=totals,
        requests=requests,
        chart_data=chart_data,
        analytics=analytics,
        forecast=forecast,
        audit_logs=audit_logs,
        notifications=notifications,
    )


@admin_bp.route("/api/analytics")
def api_analytics():
    with db.connect() as conn:
        return jsonify(build_analytics_payload(conn))


@admin_bp.route("/users")
def users():
    q = request.args.get("q", "").strip()
    role = request.args.get("role", "").strip()
    query = "SELECT id,name,email,role,phone,address,age,gender,created_at FROM users WHERE 1=1"
    params = []
    if q:
        query += " AND (lower(name) LIKE ? OR lower(email) LIKE ? OR lower(COALESCE(address,'')) LIKE ?)"
        like_q = f"%{q.lower()}%"
        params.extend([like_q, like_q, like_q])
    if role in ("admin", "donor", "recipient"):
        query += " AND role=?"
        params.append(role)
    query += " ORDER BY created_at DESC"
    with db.connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return render_template("admin/users.html", users=rows, q=q, role=role)


@admin_bp.route("/inventory", methods=["GET", "POST"])
def inventory():
    if request.method == "POST":
        blood_group = request.form.get("blood_group")
        try:
            units = int(request.form.get("units", "0"))
        except (TypeError, ValueError):
            units = -1
        try:
            reserved_units = int(request.form.get("reserved_units", "0") or 0)
        except (TypeError, ValueError):
            reserved_units = -1
        collection_date = request.form.get("collection_date")
        expiry_date = request.form.get("expiry_date")
        if blood_group not in BLOOD_GROUPS:
            flash("Select a valid blood group.", "danger")
        elif units < 0:
            flash("Inventory units cannot be negative.", "danger")
        elif reserved_units < 0 or reserved_units > units:
            flash("Reserved units must be between 0 and total units.", "danger")
        elif collection_date and expiry_date and expiry_date < collection_date:
            flash("Expiry date cannot be before the collection date.", "danger")
        else:
            now = datetime.utcnow().isoformat()
            with db.connect() as conn:
                row = conn.execute("SELECT id,units FROM inventory WHERE blood_group=?", (blood_group,)).fetchone()
                if row:
                    conn.execute(
                        "UPDATE inventory SET units=?,reserved_units=?,collection_date=?,expiry_date=?,updated_at=? WHERE id=?",
                        (units, reserved_units, collection_date, expiry_date, now, row["id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO inventory(id,blood_group,units,reserved_units,collection_date,expiry_date,updated_at) VALUES(?,?,?,?,?,?,?)",
                        (str(uuid.uuid4()), blood_group, units, reserved_units, collection_date, expiry_date, now),
                    )
                conn.execute(
                    "INSERT INTO inventory_transactions(id,blood_group,units_change,transaction_type,reference_id,created_at) VALUES(?,?,?,?,?,?)",
                    (str(uuid.uuid4()), blood_group, units - (row["units"] if row else 0), "adjustment", current_user.id, now),
                )
                conn.execute(
                    "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
                    (str(uuid.uuid4()), current_user.id, "INVENTORY_UPDATED", f"{blood_group}: {units} units (reserved {reserved_units})", now),
                )
            flash("Inventory updated.", "success")
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM inventory ORDER BY blood_group").fetchall()
        inventory_summary, totals = summarize_inventory(conn)
        transactions = conn.execute(
            "SELECT * FROM inventory_transactions ORDER BY created_at DESC LIMIT 15"
        ).fetchall()
        collections = conn.execute(
            "SELECT d.*, u.name FROM donations d JOIN users u ON u.id=d.donor_id ORDER BY d.donation_date DESC LIMIT 10"
        ).fetchall()
    chart_data = {
        "labels": [item["blood_group"] for item in inventory_summary],
        "available": [item["available_units"] for item in inventory_summary],
        "reserved": [item["reserved_units"] for item in inventory_summary],
        "expired": [item["expired_units"] for item in inventory_summary],
    }
    return render_template(
        "admin/inventory.html",
        inventory=rows,
        inventory_summary=inventory_summary,
        totals=totals,
        transactions=transactions,
        collections=collections,
        chart_data=chart_data,
    )


@admin_bp.route("/requests")
def requests():
    status = request.args.get("status", "").strip()
    priority = request.args.get("priority", "").strip()
    q = request.args.get("q", "").strip()
    query = "SELECT r.*, u.name FROM blood_requests r JOIN users u ON u.id=r.recipient_id WHERE 1=1"
    params = []
    if status in ("pending", "approved", "fulfilled", "rejected"):
        query += " AND r.status=?"
        params.append(status)
    if priority in ("normal", "urgent", "emergency"):
        query += " AND r.priority=?"
        params.append(priority)
    if q:
        query += " AND (lower(u.name) LIKE ? OR lower(r.hospital) LIKE ? OR lower(COALESCE(r.city,'')) LIKE ? OR lower(r.blood_group) LIKE ?)"
        like_q = f"%{q.lower()}%"
        params.extend([like_q, like_q, like_q, like_q])
    query += " ORDER BY r.priority='emergency' DESC, r.created_at DESC"
    with db.connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return render_template("admin/requests.html", requests=rows, status=status, priority=priority, q=q)


@admin_bp.route("/requests/<request_id>/<action>", methods=["POST"])
def process_request(request_id, action):
    if action not in ("approved", "rejected", "fulfilled"):
        flash("Invalid request action.", "danger")
        return redirect(url_for("admin.requests"))
    now = datetime.utcnow().isoformat()
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM blood_requests WHERE id=?", (request_id,)).fetchone()
        if not row:
            flash("Request not found.", "danger")
            return redirect(url_for("admin.requests"))
        if row["status"] == "fulfilled":
            flash("A fulfilled request cannot be changed.", "warning")
            return redirect(url_for("admin.requests"))
        if row["status"] == action:
            flash(f"This request is already {action}.", "warning")
            return redirect(url_for("admin.requests"))
        if action in ("approved", "fulfilled"):
            inventory_summary, _ = summarize_inventory(conn)
            group_item = next((item for item in inventory_summary if item["blood_group"] == row["blood_group"]), None)
            available_units = group_item["available_units"] if group_item else 0
            if available_units < row["units"]:
                flash("Insufficient available (unexpired, unreserved) inventory for this request.", "danger")
                return redirect(url_for("admin.requests"))
        if action == "fulfilled":
            conn.execute("UPDATE inventory SET units=units-?,updated_at=? WHERE blood_group=?", (row["units"], now, row["blood_group"]))
            conn.execute(
                "INSERT INTO inventory_transactions(id,blood_group,units_change,transaction_type,reference_id,created_at) VALUES(?,?,?,?,?,?)",
                (str(uuid.uuid4()), row["blood_group"], -row["units"], "request_fulfillment", request_id, now),
            )
        conn.execute("UPDATE blood_requests SET status=?,updated_at=? WHERE id=?", (action, now, request_id))
        conn.execute(
            "INSERT INTO notifications(id,user_id,title,message,channel,is_read,created_at) VALUES(?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), row["recipient_id"], "Blood request update", f"Your request is now {action}.", "in_app", 0, now),
        )
        conn.execute(
            "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
            (str(uuid.uuid4()), current_user.id, "REQUEST_STATUS_CHANGED", f"{request_id}: {action}", now),
        )
    flash(f"Request marked {action}.", "success")
    return redirect(url_for("admin.requests"))


@admin_bp.route("/donations")
def donations():
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT d.*, u.name FROM donations d JOIN users u ON u.id=d.donor_id ORDER BY d.donation_date DESC"
        ).fetchall()
    return render_template("admin/donations.html", donations=rows)


@admin_bp.route("/donations/add", methods=["POST"])
def add_donation():
    donor_id = request.form.get("donor_id")
    blood_group = request.form.get("blood_group")
    try:
        units = int(request.form.get("units", "1"))
    except (TypeError, ValueError):
        units = 0
    donation_date = request.form.get("donation_date")
    now = datetime.utcnow().isoformat()
    if units < 1:
        flash("Donation units must be at least 1.", "danger")
    elif blood_group not in BLOOD_GROUPS:
        flash("Select a valid blood group.", "danger")
    elif not donation_date:
        flash("Donation date is required.", "danger")
    elif donation_date > datetime.utcnow().date().isoformat():
        flash("Donation date cannot be in the future.", "danger")
    else:
        with db.connect() as conn:
            if not conn.execute("SELECT id FROM users WHERE id=? AND role='donor'", (donor_id,)).fetchone():
                flash("Donor not found.", "danger")
                return redirect(url_for("admin.donations"))
            conn.execute(
                "INSERT INTO donations(id,donor_id,blood_group,units,donation_date,status,created_at) VALUES(?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), donor_id, blood_group, units, donation_date, "completed", now),
            )
            expiry_date = (datetime.utcnow() + timedelta(days=35)).date().isoformat()
            conn.execute(
                "INSERT INTO inventory(id,blood_group,units,reserved_units,collection_date,expiry_date,updated_at) "
                "SELECT ?,?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM inventory WHERE blood_group=?)",
                (str(uuid.uuid4()), blood_group, 0, 0, donation_date, expiry_date, now, blood_group),
            )
            conn.execute("UPDATE inventory SET units=units+?,collection_date=?,updated_at=? WHERE blood_group=?", (units, donation_date, now, blood_group))
            conn.execute("UPDATE donors SET last_donation=? WHERE user_id=?", (donation_date, donor_id))
            conn.execute(
                "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
                (str(uuid.uuid4()), current_user.id, "DONATION_RECORDED", f"{donor_id}: {units} {blood_group}", now),
            )
        flash("Donation recorded and inventory updated.", "success")
    return redirect(url_for("admin.donations"))


@admin_bp.route("/reports")
def reports():
    with db.connect() as conn:
        inventory_summary, totals = summarize_inventory(conn)
        forecast = forecast_demand(conn)
        inventory = conn.execute("SELECT blood_group,units FROM inventory ORDER BY blood_group").fetchall()
        monthly = conn.execute(
            "SELECT substr(donation_date,1,7) month,COUNT(*) donations,SUM(units) units "
            "FROM donations GROUP BY substr(donation_date,1,7) ORDER BY month"
        ).fetchall()
        statuses = conn.execute("SELECT status,COUNT(*) count FROM blood_requests GROUP BY status").fetchall()
        audit = conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 25").fetchall()
    inventory_data = {
        "labels": [item["blood_group"] for item in inventory_summary],
        "values": [item["available_units"] for item in inventory_summary],
    }
    donation_data = {
        "labels": [row["month"] for row in monthly],
        "values": [row["units"] or 0 for row in monthly],
    }
    return render_template(
        "admin/reports.html",
        inventory=inventory,
        inventory_summary=inventory_summary,
        totals=totals,
        forecast=forecast,
        monthly=monthly,
        statuses=statuses,
        audit=audit,
        inventory_data=inventory_data,
        donation_data=donation_data,
    )


@admin_bp.route("/reports/export")
def export_reports():
    output = io.StringIO()
    writer = csv.writer(output)
    with db.connect() as conn:
        inventory_summary, _ = summarize_inventory(conn)
        writer.writerow(["Section", "Blood Group / ID", "Available Units", "Reserved Units", "Expired Units", "Status / Expiry"])
        for item in inventory_summary:
            writer.writerow([
                "Inventory",
                item["blood_group"],
                item["available_units"],
                item["reserved_units"],
                item["expired_units"],
                item["expiry_date"],
            ])
        writer.writerow([])
        writer.writerow(["Section", "Request ID", "Blood Group", "Units", "Priority", "Status"])
        for req in conn.execute("SELECT id,blood_group,units,priority,status FROM blood_requests ORDER BY created_at DESC").fetchall():
            writer.writerow(["BloodRequest", req["id"], req["blood_group"], req["units"], req["priority"], req["status"]])
    csv_data = output.getvalue()
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=bloodbridge_report.csv"},
    )
