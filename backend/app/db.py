import re

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config

_args = {"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, connect_args=_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def initialize_database() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        columns = {column["name"] for column in inspect(connection).get_columns("users")}
        if "is_admin" not in columns:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT FALSE")
            )
        if "username" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN username VARCHAR(32)"))

        used_usernames = {
            row[0].lower()
            for row in connection.execute(text("SELECT username FROM users WHERE username IS NOT NULL"))
        }
        legacy_users = connection.execute(
            text("SELECT id, email FROM users WHERE username IS NULL ORDER BY id")
        ).mappings().all()
        for user in legacy_users:
            base = re.sub(r"[^a-z0-9._-]", "", user["email"].split("@", 1)[0].lower()) or "reader"
            username = base[:32]
            suffix_number = 0
            while username in used_usernames:
                suffix = f"_{user['id']}" if suffix_number == 0 else f"_{user['id']}_{suffix_number}"
                username = f"{base[:32 - len(suffix)]}{suffix}"
                suffix_number += 1
            connection.execute(
                text("UPDATE users SET username = :username WHERE id = :user_id"),
                {"username": username, "user_id": user["id"]},
            )
            used_usernames.add(username)

        connection.execute(
            text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)")
        )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
