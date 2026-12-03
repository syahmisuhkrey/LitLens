# LitLens

LitLens is a bookshelf-scanning and book recommendation app.

Final Year Project developed by @syahmisuhkrey and @naufalmuhadely.

## Project layout

- `backend/app/` — FastAPI application, database models, and book-recognition services
- `frontend/` — HTML, CSS, and JavaScript served by the backend
- `scripts/` — project utilities, including the recognition evaluator

## Run locally

Start the app from the project root (the `LitLens` folder) with the backend server:

```sh
python3 -m pip install -r requirements.txt
python3 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

Then open <http://127.0.0.1:8000>. Do not open the project folder with VS Code Live Server
or `python -m http.server`: those serve files only and may show a directory listing instead
of running the app's API. Register with a name, username and
email; you can sign in using either username or email. It uses SQLite by default. To enable
real image recognition, set `GEMINI_API_KEY` or `ANTHROPIC_API_KEY` in a `.env` file;
without a provider key, demo scans are enabled by default.

## Administrator account

Create an account through the app, then grant it administrator access from the project
root:

```sh
python3 -m scripts.promote_admin admin@example.com
```

Administrators can view global statistics, promote or demote users, and delete accounts.
At least one administrator must remain, and administrators cannot delete or demote
themselves from the dashboard. Sign in with the account's username or email.

## Evaluate recognition

Place bookshelf photos and a `truth.json` file in the desired locations, then run:

```sh
python3 -m scripts.evaluate_recognition <image_folder> <truth.json>
```

Run the admin/API regression tests with:

```sh
python3 -m unittest discover -s tests -v
```

## Password

```sh
Admin - adminjago (email: admin@gmail.com); password: admin@1233
```

```sh
Testuser - testuser (email: testuser@example.com); password: urpnInk67jRZu4pI3OVm
```