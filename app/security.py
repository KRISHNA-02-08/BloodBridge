"""Production security utilities: rate limiting, account lockout, password policy, sanitization, CORS & headers."""

import os
import re
import threading
import time
from collections import defaultdict, deque
from functools import wraps

from flask import current_app, jsonify, make_response, render_template_string, request

PASSWORD_SPECIAL_RE = re.compile(r"[^A-Za-z0-9\s]")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(value, max_length=200):
    """Strip control characters, normalize whitespace, and bound length."""
    if value is None:
        return ""
    cleaned = CONTROL_CHAR_RE.sub("", str(value)).strip()
    return cleaned[:max_length]


def validate_password_strength(password, email=""):
    """Enforce strong password rules. Returns (is_valid, error_message)."""
    if not isinstance(password, str) or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must not exceed 128 characters."
    if not any(c.isupper() for c in password):
        return False, "Password must include at least one uppercase letter."
    if not any(c.islower() for c in password):
        return False, "Password must include at least one lowercase letter."
    if not any(c.isdigit() for c in password):
        return False, "Password must include at least one digit."
    if not PASSWORD_SPECIAL_RE.search(password):
        return False, "Password must include at least one special character."
    if email and email.split("@")[0].lower() in password.lower() and len(email.split("@")[0]) >= 4:
        return False, "Password must not contain your email username."
    return True, ""


class RateLimiter:
    """Thread-safe sliding-window rate limiter stored per Flask app instance."""

    def __init__(self):
        self._lock = threading.Lock()
        self._hits = defaultdict(deque)

    def is_allowed(self, key, max_requests, window_seconds):
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0


class LoginLockoutTracker:
    """Tracks failed login attempts and enforces temporary account/IP lockout."""

    def __init__(self, max_attempts=5, lockout_seconds=900):
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self._lock = threading.Lock()
        self._failures = defaultdict(list)
        self._locked_until = {}

    def _key(self, email, ip):
        return f"{(email or '').lower()}|{ip or ''}"

    def is_locked(self, email, ip):
        key = self._key(email, ip)
        now = time.monotonic()
        with self._lock:
            until = self._locked_until.get(key, 0)
            if until > now:
                return True, max(1, int(until - now))
            if key in self._locked_until:
                del self._locked_until[key]
            return False, 0

    def record_failure(self, email, ip):
        key = self._key(email, ip)
        now = time.monotonic()
        window_start = now - self.lockout_seconds
        with self._lock:
            attempts = [t for t in self._failures[key] if t > window_start]
            attempts.append(now)
            self._failures[key] = attempts
            if len(attempts) >= self.max_attempts:
                self._locked_until[key] = now + self.lockout_seconds
                return True
            return False

    def reset(self, email, ip):
        key = self._key(email, ip)
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)


def get_client_ip():
    if current_app.config.get("TRUST_PROXY"):
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.remote_addr or "127.0.0.1"


def rate_limit(max_requests=30, window_seconds=60, scope="default"):
    """Decorator enforcing sliding-window rate limits with HTTP 429 response."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_app.config.get("RATELIMIT_ENABLED", True):
                return fn(*args, **kwargs)
            limiter = current_app.extensions.get("rate_limiter")
            if limiter is None:
                return fn(*args, **kwargs)
            key = f"{scope}:{get_client_ip()}"
            allowed, retry_after = limiter.is_allowed(key, max_requests, window_seconds)
            if not allowed:
                if request.is_json or request.path.startswith("/api/") or "/api/" in request.path:
                    resp = jsonify({"error": "Too many requests. Please try again later.", "retry_after": retry_after})
                else:
                    resp = make_response(
                        render_template_string(
                            "<h1>429 Too Many Requests</h1><p>Please wait {{ s }} seconds before retrying.</p>",
                            s=retry_after,
                        )
                    )
                resp.status_code = 429
                resp.headers["Retry-After"] = str(retry_after)
                return resp
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def apply_security_headers(response):
    """Attach strict HTTP security headers and trusted-origin CORS headers."""
    csp = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com https://fonts.googleapis.com; "
        "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com data:; "
        "img-src 'self' data: https://*.tile.openstreetmap.org https://server.arcgisonline.com https://services.arcgisonline.com https://unpkg.com; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )
    response.headers.setdefault("Content-Security-Policy", csp)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(self), camera=(), microphone=()")
    if request.is_secure or os.getenv("FLASK_ENV") == "production":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    origin = request.headers.get("Origin")
    allowed_raw = current_app.config.get("ALLOWED_ORIGINS", "")
    allowed_origins = {o.strip() for o in allowed_raw.split(",") if o.strip()}
    if origin and origin in allowed_origins and "*" not in allowed_origins:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRFToken"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response
