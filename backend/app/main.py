import asyncio
import json
import math
import re
import time
from collections import Counter
from pathlib import Path
from typing import Optional

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from . import config, openlibrary, recommender
from .auth import admin_user, create_token, current_user, hash_password, verify_password
from .db import get_db, initialize_database
from .images import prepare_image
from .models import Book, Preference, ReadingItem, Scan, ScanBook, SusResponse, User
from .router import ProviderError, available_providers, extract_books

initialize_database()
app = FastAPI(title="LitLens")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")


# ---------------------------------------------------------------- schemas
class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=3, max_length=32)
    email: str
    password: str = Field(min_length=6, max_length=128)


class LoginIn(BaseModel):
    identifier: Optional[str] = None
    email: Optional[str] = None
    password: str


class PrefsIn(BaseModel):
    genres: list[str] = []
    authors: list[str] = []
    min_rating: float = Field(default=0, ge=0, le=5)


class SaveIn(BaseModel):
    book_id: int
    scan_id: Optional[int] = None
    status: str = "want"


class StatusIn(BaseModel):
    status: str


class SusIn(BaseModel):
    answers: list[int]


class AdminRoleIn(BaseModel):
    is_admin: bool


class UsernameIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)


# ---------------------------------------------------------------- helpers
def get_prefs_row(db: Session, user: User) -> Preference:
    p = db.get(Preference, user.id)
    if not p:
        p = Preference(user_id=user.id, genres="[]", authors="[]", min_rating=0.0)
        db.add(p)
        db.commit()
    return p


def prefs_dict(p: Preference) -> dict:
    return {"genres": json.loads(p.genres or "[]"), "authors": json.loads(p.authors or "[]"), "min_rating": p.min_rating or 0}


def implicit_genres(db: Session, user: User) -> list[str]:
    rows = db.execute(
        select(Book.genres).join(ReadingItem, ReadingItem.book_id == Book.id).where(ReadingItem.user_id == user.id)
    ).scalars().all()
    counts = Counter(g for r in rows for g in json.loads(r or "[]"))
    return [g for g, _ in counts.most_common(3)]


def upsert_book(db: Session, meta: dict) -> Book:
    book = db.scalar(select(Book).where(Book.ol_key == meta["ol_key"]))
    if not book:
        book = Book(ol_key=meta["ol_key"])
        db.add(book)
    book.title = meta["title"]
    book.author = meta["author"]
    book.year = meta["year"]
    book.genres = json.dumps(meta["genres"])
    book.rating = meta["rating"]
    book.ratings_count = meta["ratings_count"]
    book.cover_url = meta["cover_url"]
    db.flush()
    return book


async def verify_all(items: list[dict]) -> list[Optional[dict]]:
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient(timeout=8) as client:

        async def one(it: dict):
            async with sem:
                try:
                    return await openlibrary.lookup(client, it["title"], it["author"])
                except Exception:
                    return None

        return await asyncio.gather(*[one(i) for i in items])


def user_out(user: User, prefs: Preference) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "username": user.username,
        "email": user.email,
        "is_admin": user.is_admin,
        "preferences": prefs_dict(prefs),
    }


def admin_user_out(user: User) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "username": user.username,
        "email": user.email,
        "is_admin": user.is_admin,
        "created_at": user.created_at.isoformat(),
    }


def metrics_data(db: Session, user_id: Optional[int] = None) -> dict:
    scans_query = select(Scan)
    sus_query = select(SusResponse.score)
    if user_id is not None:
        scans_query = scans_query.where(Scan.user_id == user_id)
        sus_query = sus_query.where(SusResponse.user_id == user_id)

    scans = db.scalars(scans_query).all()
    lat = [s.latency_ms / 1000 for s in scans if s.latency_ms and s.provider != "demo"]
    with_results = [s for s in scans if s.verified_count > 0]
    sus = db.scalars(sus_query).all()
    p95 = percentile(lat, 95)
    return {
        "scans": len(scans),
        "scans_with_results": len(with_results),
        "latency_p95_s": round(p95, 2) if p95 is not None else None,
        "latency_avg_s": round(sum(lat) / len(lat), 2) if lat else None,
        "latency_runs": len(lat),
        "meets_15s": (p95 <= config.LATENCY_TARGET_S) if p95 is not None else None,
        "save_rate_pct": round(100 * sum(1 for s in with_results if s.saved_any) / len(with_results), 1)
        if with_results
        else None,
        "sus_responses": len(sus),
        "sus_avg": round(sum(sus) / len(sus), 1) if sus else None,
    }


def percentile(values: list[float], pct: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(pct / 100 * len(s)) - 1)]


# ---------------------------------------------------------------- auth + profile
@app.post("/api/auth/register")
def register(data: RegisterIn, db: Session = Depends(get_db)):
    email = data.email.strip().lower()
    username = data.username.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email address.")
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(400, "Username must be 3-32 characters: letters, numbers, dot, underscore or hyphen.")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists.")
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(409, "That username is already taken.")
    user = User(
        name=data.name.strip(),
        username=username,
        email=email,
        password_hash=hash_password(data.password),
        is_admin=False,
    )
    db.add(user)
    db.commit()
    prefs = get_prefs_row(db, user)
    return {"token": create_token(user.id), "user": user_out(user, prefs)}


@app.post("/api/auth/login")
def login(data: LoginIn, db: Session = Depends(get_db)):
    identifier = (data.identifier or data.email or "").strip().lower()
    if not identifier:
        raise HTTPException(400, "Enter your email or username.")
    user = db.scalar(
        select(User).where(or_(User.email == identifier, User.username == identifier))
    )
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Email/username or password is incorrect.")
    return {"token": create_token(user.id), "user": user_out(user, get_prefs_row(db, user))}


@app.get("/api/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_out(user, get_prefs_row(db, user))


@app.put("/api/preferences")
def save_preferences(data: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = get_prefs_row(db, user)
    p.genres = json.dumps([g for g in data.genres if g in openlibrary.GENRES])
    p.authors = json.dumps([a.strip()[:100] for a in data.authors if a.strip()][:20])
    p.min_rating = data.min_rating
    db.commit()
    return prefs_dict(p)


@app.get("/api/meta")
def meta():
    return {"genres": openlibrary.GENRES, "providers": available_providers(), "latency_target_s": config.LATENCY_TARGET_S}


# ---------------------------------------------------------------- scanning
@app.post("/api/scan")
async def scan(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    t0 = time.perf_counter()
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(raw) > config.MAX_IMAGE_MB * 1024 * 1024:
        raise HTTPException(413, f"Image is larger than {config.MAX_IMAGE_MB} MB.")
    try:
        jpeg = prepare_image(raw)
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "That file is not a readable image. Upload a JPG or PNG photo.")

    try:
        items, provider = await extract_books(jpeg)
    except ProviderError as exc:
        raise HTTPException(502, f"Book recognition failed: {exc}")
    items = items[:40]
    metas = await verify_all(items)

    prefs = prefs_dict(get_prefs_row(db, user))
    implicit = implicit_genres(db, user)
    saved_ids = set(db.scalars(select(ReadingItem.book_id).where(ReadingItem.user_id == user.id)))

    scan_row = Scan(user_id=user.id, provider=provider, detected_count=len(items))
    db.add(scan_row)
    db.flush()

    verified, unverified, seen = [], [], set()
    for it, m in zip(items, metas):
        if m is None:
            unverified.append(it)
            db.add(ScanBook(scan_id=scan_row.id, raw_title=it["title"][:500], raw_author=it["author"][:500], confidence=it["confidence"]))
        elif m["ol_key"] not in seen:
            seen.add(m["ol_key"])
            verified.append((it, upsert_book(db, m)))

    raw_by_book = {b.id: it for it, b in verified}
    kept, filtered = recommender.rank([b.to_dict() for _, b in verified], prefs, implicit)
    for r in kept + filtered:
        it = raw_by_book[r["id"]]
        r["confidence"] = it["confidence"]
        r["in_list"] = r["id"] in saved_ids
        db.add(ScanBook(scan_id=scan_row.id, book_id=r["id"], raw_title=it["title"][:500], raw_author=it["author"][:500],
                        confidence=it["confidence"], score=r["score"], reason=r["reason"]))

    scan_row.verified_count = len(verified)
    scan_row.latency_ms = int((time.perf_counter() - t0) * 1000)
    db.commit()
    return {
        "scan_id": scan_row.id,
        "provider": provider,
        "latency_ms": scan_row.latency_ms,
        "within_target": scan_row.latency_ms <= config.LATENCY_TARGET_S * 1000,
        "detected": len(items),
        "verified": len(verified),
        "recommendations": kept,
        "filtered_out": filtered,
        "unverified": unverified,
    }


@app.get("/api/scans")
def scan_history(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Scan).where(Scan.user_id == user.id).order_by(Scan.id.desc()).limit(20)).all()
    return [
        {"id": s.id, "created_at": s.created_at.isoformat(), "detected": s.detected_count, "verified": s.verified_count,
         "latency_ms": s.latency_ms, "saved_any": s.saved_any}
        for s in rows
    ]


# ---------------------------------------------------------------- reading list
def _item_out(item: ReadingItem, book: Book) -> dict:
    return {"id": item.id, "status": item.status, "created_at": item.created_at.isoformat(), "book": book.to_dict()}


@app.get("/api/reading-list")
def reading_list(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(ReadingItem, Book).join(Book, Book.id == ReadingItem.book_id)
        .where(ReadingItem.user_id == user.id).order_by(ReadingItem.id.desc())
    ).all()
    return [_item_out(i, b) for i, b in rows]


@app.post("/api/reading-list")
def add_to_list(data: SaveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.status not in {"want", "reading", "read"}:
        raise HTTPException(400, "Status must be want, reading or read.")
    book = db.get(Book, data.book_id)
    if not book:
        raise HTTPException(404, "Book not found.")
    item = db.scalar(select(ReadingItem).where(ReadingItem.user_id == user.id, ReadingItem.book_id == book.id))
    if not item:
        item = ReadingItem(user_id=user.id, book_id=book.id, status=data.status, scan_id=data.scan_id)
        db.add(item)
    if data.scan_id:
        scan_row = db.get(Scan, data.scan_id)
        if scan_row and scan_row.user_id == user.id:
            scan_row.saved_any = True  # primary success metric
    db.commit()
    return _item_out(item, book)


@app.patch("/api/reading-list/{item_id}")
def update_item(item_id: int, data: StatusIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.status not in {"want", "reading", "read"}:
        raise HTTPException(400, "Status must be want, reading or read.")
    item = db.get(ReadingItem, item_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Item not found.")
    item.status = data.status
    db.commit()
    return {"ok": True}


@app.delete("/api/reading-list/{item_id}")
def remove_item(item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    item = db.get(ReadingItem, item_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Item not found.")
    db.delete(item)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- discover (beyond the shelf)
@app.get("/api/discover")
async def discover(user: User = Depends(current_user), db: Session = Depends(get_db)):
    prefs = prefs_dict(get_prefs_row(db, user))
    genres = prefs["genres"] or implicit_genres(db, user)
    queries = [openlibrary.genre_query(g) for g in genres[:3]] + [openlibrary.author_query(a) for a in prefs["authors"][:2]]
    if not queries:
        return {"books": [], "message": "Choose some genres or authors in your profile to get suggestions."}

    async with httpx.AsyncClient(timeout=10) as client:
        results = await asyncio.gather(*[openlibrary.search_query(client, q) for q in queries], return_exceptions=True)

    saved_keys = set(db.scalars(select(Book.ol_key).join(ReadingItem, ReadingItem.book_id == Book.id).where(ReadingItem.user_id == user.id)))
    metas, seen = [], set()
    for res in results:
        if isinstance(res, Exception):
            continue
        for m in res:
            if m["ol_key"] in seen or m["ol_key"] in saved_keys or m["ratings_count"] < 10:
                continue
            seen.add(m["ol_key"])
            metas.append(m)
    books = [upsert_book(db, m).to_dict() for m in metas]
    db.commit()
    kept, _ = recommender.rank(books, prefs, implicit_genres(db, user))
    return {"books": kept[:16], "message": "" if kept else "No suggestions found right now. Try again later."}


# ---------------------------------------------------------------- evaluation (SUS + metrics)
@app.post("/api/sus")
def submit_sus(data: SusIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if len(data.answers) != 10 or any(a < 1 or a > 5 for a in data.answers):
        raise HTTPException(400, "Answer all 10 statements with a value from 1 to 5.")
    total = sum((a - 1) if i % 2 == 0 else (5 - a) for i, a in enumerate(data.answers))
    score = total * 2.5
    db.add(SusResponse(user_id=user.id, answers=json.dumps(data.answers), score=score))
    db.commit()
    return {"score": score}


@app.get("/api/metrics")
def metrics(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return metrics_data(db, user.id)


@app.get("/api/admin/metrics")
def admin_metrics(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    result = metrics_data(db)
    result["users"] = db.scalar(select(func.count(User.id))) or 0
    return result


@app.get("/api/admin/users")
def admin_users(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.id)).all()
    return [admin_user_out(user) for user in users]


@app.patch("/api/admin/users/{user_id}/username")
def update_admin_username(
    user_id: int,
    data: UsernameIn,
    admin: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    username = data.username.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(400, "Username must be 3-32 characters: letters, numbers, dot, underscore or hyphen.")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Account not found.")
    duplicate = db.scalar(
        select(User.id).where(User.username == username, User.id != user_id)
    )
    if duplicate:
        raise HTTPException(409, "That username is already taken.")
    user.username = username
    db.commit()
    return admin_user_out(user)


@app.patch("/api/admin/users/{user_id}/role")
def update_admin_role(
    user_id: int,
    data: AdminRoleIn,
    admin: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Account not found.")
    if user.id == admin.id and not data.is_admin:
        raise HTTPException(400, "You cannot remove your own administrator access.")
    if user.is_admin and not data.is_admin:
        admin_count = db.scalar(select(func.count(User.id)).where(User.is_admin.is_(True))) or 0
        if admin_count <= 1:
            raise HTTPException(409, "At least one administrator account must remain.")
    user.is_admin = data.is_admin
    db.commit()
    return admin_user_out(user)


@app.delete("/api/admin/users/{user_id}")
def delete_admin_user(user_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Account not found.")
    if user.id == admin.id:
        raise HTTPException(400, "You cannot delete your own account.")
    if user.is_admin:
        admin_count = db.scalar(select(func.count(User.id)).where(User.is_admin.is_(True))) or 0
        if admin_count <= 1:
            raise HTTPException(409, "At least one administrator account must remain.")

    scan_ids = select(Scan.id).where(Scan.user_id == user_id)
    db.execute(delete(ScanBook).where(ScanBook.scan_id.in_(scan_ids)))
    db.execute(delete(ReadingItem).where(ReadingItem.user_id == user_id))
    db.execute(delete(SusResponse).where(SusResponse.user_id == user_id))
    db.execute(delete(Preference).where(Preference.user_id == user_id))
    db.execute(delete(Scan).where(Scan.user_id == user_id))
    db.delete(user)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- frontend
STATIC = Path(__file__).resolve().parents[2] / "frontend"


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/", StaticFiles(directory=STATIC), name="static")
