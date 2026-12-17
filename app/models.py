from flask_login import UserMixin

from app.database import db


class User(UserMixin):
    def __init__(self, row):
        self.id = row["id"]
        self.name = row["name"]
        self.email = row["email"]
        self.password_hash = row["password_hash"]
        self.role = row["role"]
        self.phone = row["phone"]
        self.address = row["address"]
        self.age = row["age"] if "age" in row.keys() else None
        self.gender = row["gender"] if "gender" in row.keys() else None
        self.created_at = row["created_at"]

    @staticmethod
    def get_by_id(user_id):
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return User(row) if row else None

    @staticmethod
    def get_by_email(email):
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email=?", (email.lower(),)).fetchone()
        return User(row) if row else None
