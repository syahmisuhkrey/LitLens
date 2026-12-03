import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import httpx
from sqlalchemy import func, inspect, select

_test_directory = tempfile.TemporaryDirectory(prefix="litlens-admin-tests-")
_database_path = Path(_test_directory.name) / "litlens.db"
with sqlite3.connect(_database_path) as connection:
    connection.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            name VARCHAR(120) NOT NULL,
            email VARCHAR(255) NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL,
            created_at DATETIME NOT NULL
        )
        """
    )
    connection.execute(
        "INSERT INTO users (name, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
        ("Legacy Reader", "legacy@example.com", "not-a-real-hash", "2026-01-01 00:00:00"),
    )
os.environ["DATABASE_URL"] = f"sqlite:///{_database_path}"

from backend.app.db import Base, SessionLocal, engine, initialize_database
from backend.app.main import app
from backend.app.models import Book, Preference, ReadingItem, Scan, ScanBook, SusResponse, User

_user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
with SessionLocal() as _db:
    _legacy_user = _db.scalar(select(User).where(User.email == "legacy@example.com"))
LEGACY_SCHEMA_MIGRATED = "is_admin" in _user_columns
LEGACY_USERNAME_BACKFILLED = bool(_legacy_user and _legacy_user.username == "legacy")


class AdminApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        Base.metadata.drop_all(engine)
        initialize_database()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def register(self, email):
        response = await self.client.post(
            "/api/auth/register",
            json={
                "name": email.split("@")[0],
                "username": email.split("@")[0],
                "email": email,
                "password": "test-pass-123",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["token"]

    async def test_existing_users_table_gets_admin_column(self):
        self.assertTrue(LEGACY_SCHEMA_MIGRATED)
        self.assertIn("username", _user_columns)
        self.assertTrue(LEGACY_USERNAME_BACKFILLED)

    async def test_regular_users_cannot_access_admin_api(self):
        token = await self.register("reader@example.com")
        response = await self.client.get(
            "/api/admin/users",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 403)

    async def test_admin_can_view_stats_manage_roles_and_delete_accounts(self):
        admin_email = "admin@example.com"
        reader_email = "reader@example.com"
        admin_token = await self.register(admin_email)
        reader_token = await self.register(reader_email)
        with SessionLocal() as db:
            admin = db.scalar(select(User).where(User.email == admin_email))
            reader = db.scalar(select(User).where(User.email == reader_email))
            admin.is_admin = True
            admin_id = admin.id
            scan = Scan(user_id=reader.id, provider="demo", detected_count=1)
            db.add(scan)
            db.flush()
            book = Book(ol_key="/works/test", title="Test Book", author="Test Author")
            db.add(book)
            db.flush()
            db.add_all(
                [
                    ScanBook(scan_id=scan.id, raw_title="Test Book"),
                    ReadingItem(user_id=reader.id, book_id=book.id, scan_id=scan.id),
                    SusResponse(user_id=reader.id, answers="[]", score=75),
                ]
            )
            reader_id = reader.id
            db.commit()

        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        reader_headers = {"Authorization": f"Bearer {reader_token}"}
        response = await self.client.get("/api/admin/users", headers=admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        accounts = response.json()
        self.assertEqual(len(accounts), 2)
        self.assertNotIn("password_hash", accounts[0])

        response = await self.client.patch(
            f"/api/admin/users/{admin_id}/username",
            json={"username": "adminjago"},
            headers=admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["username"], "adminjago")
        response = await self.client.post(
            "/api/auth/login",
            json={"identifier": "adminjago", "password": "test-pass-123"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["user"]["is_admin"])
        response = await self.client.patch(
            f"/api/admin/users/{reader_id}/username",
            json={"username": "adminjago"},
            headers=admin_headers,
        )
        self.assertEqual(response.status_code, 409)
        response = await self.client.post(
            "/api/auth/login",
            json={"identifier": reader_email, "password": "test-pass-123"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["user"]["is_admin"])

        response = await self.client.get("/api/admin/metrics", headers=admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["users"], 2)
        self.assertEqual(response.json()["scans"], 1)

        response = await self.client.get("/api/metrics", headers=reader_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["scans"], 1)

        response = await self.client.patch(
            f"/api/admin/users/{reader_id}/role",
            json={"is_admin": True},
            headers=admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["is_admin"])

        response = await self.client.patch(
            f"/api/admin/users/{reader_id}/role",
            json={"is_admin": False},
            headers=admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["is_admin"])

        response = await self.client.delete(
            f"/api/admin/users/{reader_id}",
            headers=admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        with SessionLocal() as db:
            self.assertIsNone(db.get(User, reader_id))
            self.assertEqual(
                db.scalar(select(func.count(Preference.user_id)).where(Preference.user_id == reader_id)),
                0,
            )
            self.assertEqual(db.scalar(select(func.count(Scan.id))), 0)
            self.assertEqual(db.scalar(select(func.count(ScanBook.id))), 0)
            self.assertEqual(db.scalar(select(func.count(ReadingItem.id))), 0)
            self.assertEqual(db.scalar(select(func.count(SusResponse.id))), 0)

        response = await self.client.delete(
            f"/api/admin/users/{admin_id}",
            headers=admin_headers,
        )
        self.assertEqual(response.status_code, 400)
        response = await self.client.patch(
            f"/api/admin/users/{admin_id}/role",
            json={"is_admin": False},
            headers=admin_headers,
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
