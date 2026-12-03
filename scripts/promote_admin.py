"""Grant administrator access to an existing LitLens account."""
import sys

from sqlalchemy import select

from backend.app.db import SessionLocal, initialize_database
from backend.app.models import User


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 -m scripts.promote_admin <email>")

    email = sys.argv[1].strip().lower()
    initialize_database()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if not user:
            sys.exit("Account not found. Create it in LitLens before granting admin access.")
        if user.is_admin:
            print(f"{user.email} already has administrator access.")
            return
        user.is_admin = True
        db.commit()
        print(f"Administrator access granted to {user.email}.")


if __name__ == "__main__":
    main()
