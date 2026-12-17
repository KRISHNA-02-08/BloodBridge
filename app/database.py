import os
import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin','donor','recipient')),
    phone TEXT,
    address TEXT,
    age INTEGER,
    gender TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS donors (
    id TEXT PRIMARY KEY,
    user_id TEXT UNIQUE NOT NULL,
    blood_group TEXT NOT NULL,
    available INTEGER NOT NULL DEFAULT 1,
    eligible INTEGER NOT NULL DEFAULT 1,
    last_donation TEXT,
    city TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS recipients (
    id TEXT PRIMARY KEY,
    user_id TEXT UNIQUE NOT NULL,
    required_blood_group TEXT,
    hospital TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS inventory (
    id TEXT PRIMARY KEY,
    blood_group TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 0,
    reserved_units INTEGER NOT NULL DEFAULT 0,
    collection_date TEXT,
    expiry_date TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS blood_requests (
    id TEXT PRIMARY KEY,
    recipient_id TEXT NOT NULL,
    blood_group TEXT NOT NULL,
    units INTEGER NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    hospital TEXT NOT NULL,
    priority TEXT NOT NULL,
    reason TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(recipient_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS donations (
    id TEXT PRIMARY KEY,
    donor_id TEXT NOT NULL,
    blood_group TEXT NOT NULL,
    units INTEGER NOT NULL,
    donation_date TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(donor_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    channel TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    action TEXT NOT NULL,
    details TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_transactions (
    id TEXT PRIMARY KEY,
    blood_group TEXT NOT NULL,
    units_change INTEGER NOT NULL,
    transaction_type TEXT NOT NULL,
    reference_id TEXT,
    created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path):
        self.path = path

    def connect(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init(self):
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self.ensure_user_profile_columns(conn)
            self.ensure_blood_request_city(conn)
            self.ensure_inventory_columns(conn)
            self.seed(conn)
            self.ensure_member_profiles(conn)

    def ensure_inventory_columns(self, conn):
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(inventory)").fetchall()}
        if "reserved_units" not in columns:
            conn.execute("ALTER TABLE inventory ADD COLUMN reserved_units INTEGER NOT NULL DEFAULT 0")

    def ensure_user_profile_columns(self, conn):
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "age" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN age INTEGER")
        if "gender" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN gender TEXT")

    def ensure_blood_request_city(self, conn):
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(blood_requests)").fetchall()}
        if "city" not in columns:
            conn.execute("ALTER TABLE blood_requests ADD COLUMN city TEXT NOT NULL DEFAULT ''")
            conn.execute(
                "UPDATE blood_requests SET city=COALESCE(("
                "SELECT address FROM users WHERE users.id=blood_requests.recipient_id"
                "), '')"
            )

    def seed(self, conn):
        now = datetime.utcnow().isoformat()
        demo_users = [
            ("admin-demo", "Administrator", "admin@bloodbridge.demo", "Admin@123", "admin", "+91 9000000001"),
            ("donor-demo", "Demo Donor", "donor@bloodbridge.demo", "Donor@123", "donor", "+91 9000000002"),
            ("recipient-demo", "Demo Recipient", "recipient@bloodbridge.demo", "Recipient@123", "recipient", "+91 9000000003"),
        ]
        for uid, name, email, password, role, phone in demo_users:
            if not conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
                conn.execute(
                    "INSERT INTO users(id,name,email,password_hash,role,phone,address,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (uid, name, email, generate_password_hash(password), role, phone, "Demo City", now),
                )
        if not conn.execute("SELECT 1 FROM donors WHERE user_id='donor-demo'").fetchone():
            conn.execute(
                "INSERT INTO donors(id,user_id,blood_group,available,eligible,last_donation,city,created_at) VALUES(?,?,?,?,?,?,?,?)",
                ("donor-profile-demo", "donor-demo", "O+", 1, 1, None, "Hyderabad", now),
            )
        if not conn.execute("SELECT 1 FROM recipients WHERE user_id='recipient-demo'").fetchone():
            conn.execute(
                "INSERT INTO recipients(id,user_id,required_blood_group,hospital,created_at) VALUES(?,?,?,?,?)",
                ("recipient-profile-demo", "recipient-demo", None, "City Hospital", now),
            )
        for group, units in [("A+", 12), ("A-", 4), ("B+", 8), ("B-", 3), ("AB+", 6), ("AB-", 2), ("O+", 14), ("O-", 5)]:
            exists = conn.execute("SELECT id FROM inventory WHERE blood_group=?", (group,)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO inventory(id,blood_group,units,collection_date,expiry_date,updated_at) VALUES(?,?,?,?,?,?)",
                    (str(uuid.uuid4()), group, units, now[:10], (datetime.utcnow()+timedelta(days=35)).date().isoformat(), now),
                )

    def ensure_member_profiles(self, conn):
        now = datetime.utcnow().isoformat()
        users = conn.execute("SELECT id,role,address FROM users").fetchall()
        for user in users:
            if not conn.execute("SELECT 1 FROM donors WHERE user_id=?", (user["id"],)).fetchone():
                conn.execute(
                    "INSERT INTO donors(id,user_id,blood_group,available,eligible,last_donation,city,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), user["id"], "Unknown", 0, 0, None, user["address"] or "", now),
                )
            if not conn.execute("SELECT 1 FROM recipients WHERE user_id=?", (user["id"],)).fetchone():
                conn.execute(
                    "INSERT INTO recipients(id,user_id,required_blood_group,hospital,created_at) VALUES(?,?,?,?,?)",
                    (str(uuid.uuid4()), user["id"], None, "", now),
                )


db = Database(os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), "..", "instance", "bloodbridge.db")))


def init_database(app):
    global db
    path = app.config["SQLITE_PATH"]
    if not os.path.isabs(path):
        path = os.path.join(app.root_path, "..", path)
    db.path = os.path.abspath(path)
    db.init()
