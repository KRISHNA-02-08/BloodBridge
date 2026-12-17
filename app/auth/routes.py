import uuid
from datetime import datetime

from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from app.database import db
from app.models import User
from app.security import get_client_ip, rate_limit, sanitize_text, validate_password_strength

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
GENDERS = ("Male", "Female", "Other", "Prefer not to say")


@auth_bp.route("/register", methods=["GET", "POST"])
@rate_limit(max_requests=10, window_seconds=60, scope="auth_register")
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.landing"))
    if request.method == "POST":
        name = sanitize_text(request.form.get("name"), max_length=120)
        raw_email = sanitize_text(request.form.get("email"), max_length=160).lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "")
        phone = sanitize_text(request.form.get("phone"), max_length=32)
        blood_group = request.form.get("blood_group", "")
        city = sanitize_text(request.form.get("city"), max_length=100)
        age = request.form.get("age", "").strip()
        gender = request.form.get("gender", "")

        try:
            email = validate_email(raw_email, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            email = ""

        try:
            age_value = int(age)
        except (TypeError, ValueError):
            age_value = 0

        pw_ok, pw_error = validate_password_strength(password, email)
        if (
            not name
            or not email
            or not pw_ok
            or role not in ("donor", "recipient")
            or blood_group not in BLOOD_GROUPS
            or age_value < 18
            or age_value > 100
            or gender not in GENDERS
        ):
            flash(
                pw_error
                or "Complete all required fields. Age must be 18-100, and password must meet complexity rules.",
                "danger",
            )
        else:
            with db.connect() as conn:
                if conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
                    duplicate_email = True
                else:
                    duplicate_email = False
                    uid = str(uuid.uuid4())
                    now = datetime.utcnow().isoformat()
                    conn.execute(
                        "INSERT INTO users(id,name,email,password_hash,role,phone,address,age,gender,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (uid, name, email, generate_password_hash(password, method="scrypt"), role, phone, city, age_value, gender, now),
                    )
                    conn.execute(
                        "INSERT INTO donors(id,user_id,blood_group,available,eligible,last_donation,city,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (str(uuid.uuid4()), uid, blood_group, 1 if role == "donor" else 0,
                         1 if role == "donor" else 0, None, city, now),
                    )
                    conn.execute(
                        "INSERT INTO recipients(id,user_id,required_blood_group,hospital,created_at) VALUES(?,?,?,?,?)",
                        (str(uuid.uuid4()), uid, None, "", now),
                    )
                    conn.execute(
                        "INSERT INTO notifications(id,user_id,title,message,channel,is_read,created_at) VALUES(?,?,?,?,?,?,?)",
                        (str(uuid.uuid4()), uid, "Welcome to BloodBridge", "Your account has been created successfully.", "in_app", 0, now),
                    )
                    conn.execute(
                        "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
                        (str(uuid.uuid4()), uid, "USER_REGISTERED", f"Role: {role}", now),
                    )
            if duplicate_email:
                flash("An account with this email already exists.", "danger")
                return render_template("auth/register.html")
            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
@rate_limit(max_requests=15, window_seconds=60, scope="auth_login")
def login():
    if current_user.is_authenticated:
        if current_user.role == "admin":
            return redirect(url_for("admin.dashboard"))
        if current_user.role == "donor":
            return redirect(url_for("donor.dashboard"))
        return redirect(url_for("recipient.dashboard"))
    if request.method == "POST":
        email = sanitize_text(request.form.get("email"), max_length=160).lower()
        password = request.form.get("password", "")
        ip = get_client_ip()
        tracker = current_app.extensions.get("lockout_tracker")

        if tracker:
            locked, retry_after = tracker.is_locked(email, ip)
            if locked:
                flash(f"Too many failed login attempts. Please try again in {max(1, retry_after // 60)} minute(s).", "danger")
                return render_template("auth/login.html"), 429

        user = User.get_by_email(email) if email else None
        if user and check_password_hash(user.password_hash, password):
            if tracker:
                tracker.reset(email, ip)
            remember_me = request.form.get("remember") == "on"
            # Prevent session fixation by clearing old session data before login
            session.clear()
            login_user(user, remember=remember_me)
            session.permanent = True
            flash("Welcome back!", "success")
            if user.role == "admin":
                return redirect(url_for("admin.dashboard"))
            if user.role == "donor":
                return redirect(url_for("donor.dashboard"))
            return redirect(url_for("recipient.dashboard"))

        if tracker:
            just_locked = tracker.record_failure(email, ip)
            if just_locked:
                with db.connect() as conn:
                    conn.execute(
                        "INSERT INTO audit_logs(id,user_id,action,details,created_at) VALUES(?,?,?,?,?)",
                        (str(uuid.uuid4()), None, "AUTH_LOCKOUT", f"IP: {ip}", datetime.utcnow().isoformat()),
                    )
        flash("Invalid email or password.", "danger")
    return render_template("auth/login.html")


@auth_bp.route("/forgot-password")
@rate_limit(max_requests=5, window_seconds=60, scope="auth_forgot")
def forgot_password():
    flash(
        "Password resets are not automated for this demo. Please contact your organization's administrator.",
        "info",
    )
    return redirect(url_for("auth.login"))


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
