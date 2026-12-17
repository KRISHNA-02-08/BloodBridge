import logging
import os
from datetime import timedelta

from flask import Flask, jsonify, render_template_string, request
from flask_wtf.csrf import CSRFProtect
from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix

from app.database import db, init_database
from app.extensions import login_manager
from app.security import LoginLockoutTracker, RateLimiter, apply_security_headers

csrf = CSRFProtect()


def create_app(config_object=None):
    load_dotenv()
    is_prod = os.getenv("FLASK_ENV") == "production"
    secret_key = os.getenv("SECRET_KEY")

    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=secret_key,
        DATABASE_MODE=os.getenv("DATABASE_MODE", "sqlite"),
        SQLITE_PATH=os.getenv("SQLITE_PATH", "instance/bloodbridge.db"),
        AWS_REGION=os.getenv("AWS_REGION", "us-east-1"),
        SNS_TOPIC_ARN=os.getenv("SNS_TOPIC_ARN", ""),
        ALLOWED_ORIGINS=os.getenv("ALLOWED_ORIGINS", ""),
        TRUST_PROXY=os.getenv("TRUST_PROXY", "0") == "1",
        RATELIMIT_ENABLED=os.getenv("RATELIMIT_ENABLED", "1") == "1",
        MAX_CONTENT_LENGTH=int(os.getenv("MAX_CONTENT_LENGTH", str(2 * 1024 * 1024))),
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=is_prod,
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SAMESITE="Lax",
        REMEMBER_COOKIE_SECURE=is_prod,
        WTF_CSRF_TIME_LIMIT=None,
    )
    if config_object:
        if isinstance(config_object, dict):
            app.config.update(config_object)
        else:
            app.config.from_object(config_object)

    if not app.config.get("SECRET_KEY"):
        if is_prod:
            raise RuntimeError("SECRET_KEY must be configured in the environment for production.")
        app.config["SECRET_KEY"] = os.urandom(32)
    elif is_prod and len(str(app.config["SECRET_KEY"])) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 characters in production.")

    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    logging.basicConfig(
        level=logging.INFO if is_prod else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    app.extensions["rate_limiter"] = RateLimiter()
    app.extensions["lockout_tracker"] = LoginLockoutTracker(max_attempts=5, lockout_seconds=900)

    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"
    login_manager.session_protection = "strong"

    from app.models import User

    @login_manager.user_loader
    def load_user(user_id):
        return User.get_by_id(user_id)

    init_database(app)

    @app.context_processor
    def user_profile_context():
        from flask_login import current_user
        if not current_user.is_authenticated:
            return {}
        with db.connect() as conn:
            donor = conn.execute(
                "SELECT blood_group, city FROM donors WHERE user_id=?",
                (current_user.id,),
            ).fetchone()
            recent_notifications = conn.execute(
                "SELECT id, title, message, is_read, created_at FROM notifications "
                "WHERE user_id=? ORDER BY created_at DESC LIMIT 8",
                (current_user.id,),
            ).fetchall()
            unread_count = sum(1 for n in recent_notifications if not n["is_read"])
        return {
            "profile_blood_group": donor["blood_group"] if donor else "",
            "profile_city": donor["city"] if donor else current_user.address,
            "recent_notifications": recent_notifications,
            "unread_notifications_count": unread_count,
        }

    app.after_request(apply_security_headers)

    for code, title in ((400, "Bad Request"), (403, "Forbidden"), (404, "Not Found"), (500, "Internal Server Error")):
        @app.errorhandler(code)
        def handle_error(err, status_code=code, error_title=title):
            if request.is_json or "/api/" in request.path:
                return jsonify({"error": error_title}), status_code
            return render_template_string(
                "<h1>{{ code }} {{ title }}</h1><p>The request could not be completed.</p>",
                code=status_code,
                title=error_title,
            ), status_code

    from app.auth.routes import auth_bp
    from app.admin.routes import admin_bp
    from app.donor.routes import donor_bp
    from app.recipient.routes import recipient_bp
    from app.main.routes import main_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(donor_bp)
    app.register_blueprint(recipient_bp)

    return app
