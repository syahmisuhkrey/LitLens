import os

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


_db = os.getenv("DATABASE_URL", "sqlite:///./litlens.db").strip()
if _db.startswith("postgres://"):
    _db = _db.replace("postgres://", "postgresql+psycopg2://", 1)
elif _db.startswith("postgresql://"):
    _db = _db.replace("postgresql://", "postgresql+psycopg2://", 1)
DATABASE_URL = _db

SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")
TOKEN_HOURS = int(os.getenv("TOKEN_HOURS", "72"))

MODEL_PROVIDERS = [p.strip().lower() for p in os.getenv("MODEL_PROVIDERS", "gemini,claude").split(",") if p.strip()]
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
MODEL_TIMEOUT = float(os.getenv("MODEL_TIMEOUT", "25"))

DEMO_FALLBACK = _bool("DEMO_FALLBACK", "true")
MAX_IMAGE_MB = int(os.getenv("MAX_IMAGE_MB", "10"))
LATENCY_TARGET_S = 15
