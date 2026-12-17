import os

class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    DATABASE_MODE = os.getenv("DATABASE_MODE", "sqlite")
    SQLITE_PATH = os.getenv("SQLITE_PATH", "instance/bloodbridge.db")
