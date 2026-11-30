"""Open Library: verify recognised titles and fetch authors, genres, ratings and covers."""
import re
from difflib import SequenceMatcher
from typing import Optional

import httpx

SEARCH_URL = "https://openlibrary.org/search.json"
HEADERS = {"User-Agent": "LitLens/1.0 (university final year project)"}
FIELDS = "key,title,author_name,first_publish_year,subject,ratings_average,ratings_count,cover_i,edition_count"
MATCH_THRESHOLD = 0.62

# (display name, regex on lower-cased Open Library subject, subject used when discovering books)
GENRE_RULES = [
    ("Fantasy", r"fantasy|magic|dragons", "fantasy"),
    ("Science Fiction", r"science fiction|sci-fi|dystopia", "science fiction"),
    ("Mystery", r"mystery|detective", "mystery"),
    ("Thriller", r"thriller|suspense|crime", "thriller"),
    ("Romance", r"romance|love stories", "romance"),
    ("Horror", r"horror|ghost|vampire", "horror"),
    ("Historical Fiction", r"historical fiction", "historical fiction"),
    ("Classics", r"classic", "classics"),
    ("Young Adult", r"young adult", "young adult"),
    ("Children", r"juvenile|children", "children"),
    ("Fiction", r"(?<!non-)\bfiction\b|novel", "fiction"),
    ("Biography", r"biograph|autobiograph|memoir", "biography"),
    ("History", r"\bhistory\b", "history"),
    ("Self-help", r"self-help|self help|personal development|habit|motivation", "self help"),
    ("Business", r"business|management|entrepreneur|leadership", "business"),
    ("Economics", r"economic|finance|investing", "economics"),
    ("Psychology", r"psycholog", "psychology"),
    ("Philosophy", r"philosoph", "philosophy"),
    ("Religion & Spirituality", r"islam|religion|spiritual|christian|buddhis", "religion"),
    ("Science", r"physics|biology|chemistry|astronomy|natural science|evolution", "science"),
    ("Technology", r"computer|programming|technology|artificial intelligence|software", "technology"),
    ("Poetry", r"poetry|poems", "poetry"),
    ("Comics & Manga", r"comic|manga|graphic novel", "comics"),
    ("Cooking", r"cooking|cookery|recipes", "cooking"),
    ("Travel", r"travel|voyages", "travel"),
]
GENRES = [g[0] for g in GENRE_RULES]
_SUBJECT_BY_GENRE = {g[0]: g[2] for g in GENRE_RULES}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (text or "").lower())).strip()


def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    short_b = normalize((b or "").split(":")[0])
    return max(SequenceMatcher(None, na, nb).ratio(), SequenceMatcher(None, na, short_b).ratio())


def genres_from_subjects(subjects: list[str]) -> list[str]:
    found = []
    lowered = [s.lower() for s in subjects]
    for name, pattern, _ in GENRE_RULES:
        if any(re.search(pattern, s) for s in lowered):
            found.append(name)
    return found[:5]


def to_meta(doc: dict) -> dict:
    rating = doc.get("ratings_average")
    cover = doc.get("cover_i")
    return {
        "ol_key": doc["key"],
        "title": doc.get("title", "")[:500],
        "author": ", ".join((doc.get("author_name") or [])[:2])[:500],
        "year": doc.get("first_publish_year"),
        "genres": genres_from_subjects(doc.get("subject") or []),
        "rating": round(float(rating), 2) if rating else None,
        "ratings_count": int(doc.get("ratings_count") or 0),
        "cover_url": f"https://covers.openlibrary.org/b/id/{cover}-M.jpg" if cover else None,
    }


async def lookup(client: httpx.AsyncClient, title: str, author: str = "") -> Optional[dict]:
    attempts = []
    if author:
        attempts.append({"title": title, "author": author})
    attempts.append({"title": title})
    attempts.append({"q": title})
    for params in attempts:
        r = await client.get(SEARCH_URL, params={**params, "limit": 6, "fields": FIELDS}, headers=HEADERS)
        r.raise_for_status()
        best, best_score = None, 0.0
        for doc in r.json().get("docs", []):
            s = similarity(title, doc.get("title", ""))
            if author and doc.get("author_name"):
                s = 0.8 * s + 0.2 * max(similarity(author, a) for a in doc["author_name"])
            if s > best_score:
                best, best_score = doc, s
        if best and best_score >= MATCH_THRESHOLD:
            meta = to_meta(best)
            meta["match"] = round(best_score, 2)
            return meta
    return None


async def search_query(client: httpx.AsyncClient, q: str, limit: int = 10) -> list[dict]:
    r = await client.get(
        SEARCH_URL,
        params={"q": q, "sort": "rating", "limit": limit, "fields": FIELDS},
        headers=HEADERS,
    )
    r.raise_for_status()
    return [to_meta(d) for d in r.json().get("docs", []) if d.get("ratings_average")]


def genre_query(genre: str) -> str:
    return f'subject:"{_SUBJECT_BY_GENRE.get(genre, genre.lower())}"'


def author_query(author: str) -> str:
    return f'author:"{author}"'
