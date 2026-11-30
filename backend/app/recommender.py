"""Content-based filtering: score each identified book against the user's profile."""
from .openlibrary import normalize

W_GENRE, W_AUTHOR, W_RATING = 0.45, 0.30, 0.25


def score(book: dict, prefs: dict, implicit_genres: list[str]) -> tuple[float, str]:
    rating = book.get("rating")
    rating_s = rating / 5 if rating else 0.5  # unrated books get a neutral value
    pg = set(prefs.get("genres", []))
    ig = set(implicit_genres) - pg
    authors = [normalize(a) for a in prefs.get("authors", []) if a.strip()]
    bg = set(book.get("genres", []))

    rating_txt = None
    if rating:
        n = book.get("ratings_count") or 0
        rating_txt = f"Rated {rating:.1f}/5" + (f" ({n:,} ratings)" if n else "")

    if not (pg or ig or authors):
        return rating_s, rating_txt or "No rating yet. Set your preferences for better picks"

    reasons = []
    matched = bg & pg
    g = min(1.0, len(matched) / max(1, min(len(pg), 2))) if pg else 0.0
    if matched:
        reasons.append("Matches your genres: " + ", ".join(sorted(matched)))
    imatch = bg & ig
    if imatch:
        g = min(1.0, g + 0.5 * min(1.0, len(imatch) / 2))
        reasons.append("Similar to your reading list: " + ", ".join(sorted(imatch)))

    book_author = normalize(book.get("author", ""))
    a = 1.0 if any(pa and pa in book_author for pa in authors) else 0.0
    if a:
        reasons.append("By an author you like")

    if rating_txt:
        reasons.append(rating_txt)
    total = W_GENRE * g + W_AUTHOR * a + W_RATING * rating_s
    return total, " · ".join(reasons) or "No strong match with your preferences"


def rank(books: list[dict], prefs: dict, implicit_genres: list[str]) -> tuple[list[dict], list[dict]]:
    """Returns (kept, filtered_out_by_min_rating), best first."""
    kept, filtered = [], []
    min_rating = prefs.get("min_rating") or 0
    for b in books:
        s, reason = score(b, prefs, implicit_genres)
        item = {**b, "score": round(s * 100), "reason": reason}
        if min_rating and b.get("rating") is not None and b["rating"] < min_rating:
            filtered.append(item)
        else:
            kept.append(item)
    kept.sort(key=lambda x: (-x["score"], -(x.get("rating") or 0)))
    return kept, filtered
