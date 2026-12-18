# Examination Management Portal (MAD1)

Original Flask + SQLite + Bootstrap 5 examination portal, prepared for Render.
The existing routes, templates, models and API are retained.

## Deploy to Render (existing or new Web Service)

1. Extract this ZIP. Put the extracted files at the **root** of your GitHub repository (including hidden files .python-version and .gitignore). Do not upload the ZIP itself.
2. Commit/push the changes. In your existing Render service, open Settings; or create a new Web Service connected to this repo.
3. Select Python 3, the correct branch, and leave Root Directory empty if app.py is at the repository root.
4. Set Build Command:
   ```bash
   python -m pip install -r requirements.txt
   ```
5. Set Start Command:
   ```bash
   python -m gunicorn --bind 0.0.0.0:$PORT --workers 1 wsgi:app
   ```
6. In Environment, add these variables before deployment:
   - SECRET_KEY: generate a strong random value (locally run `python -c "import secrets; print(secrets.token_hex(32))"`).
   - ADMIN_PASSWORD: choose your own strong password, at least 12 characters. It is used to seed the first administrator on a fresh database.
7. Save settings, then Manual Deploy > Clear build cache & deploy.
8. Open the Render service URL. Username: admin. Password: the ADMIN_PASSWORD you set.

Alternatively, create a new Render Blueprint from this repository using render.yaml.
It configures the build/start commands, generates SECRET_KEY, and asks for ADMIN_PASSWORD.

If your existing repository previously tracked emp.db, remove it from Git (keep a
private backup first); simply adding .gitignore does not remove already tracked files.
Never publish real student data or password hashes.

## Local run (Windows PowerShell)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. On a brand-new local DB only, the default
username is admin and the local-only fallback password is Admin@1233
unless you set ADMIN_PASSWORD yourself. Set SECRET_KEY for stable sessions.
Gunicorn is used by Linux/Render, not required to run the local Flask server.

## Database and security

The source archive contained an existing SQLite database with user accounts and
sample records. It is deliberately omitted from the public deployment package.
The original ZIP is unchanged. This project creates a fresh SQLite database at
startup. For local use only, you can restore the original database from your
private backup if you need those records (existing credentials remain unchanged).

Render free Web Services use an ephemeral filesystem: SQLite changes can vanish
on restart or redeploy. For a paid service with a persistent disk, mount it and set
EMP_DB_PATH to an absolute path on that disk (for example /var/data/emp.db).
Back up any existing database before migrating. This release does not migrate to
PostgreSQL or perform a full application security audit. Do not use it for real
student records without reviewing the original application security and storage.

## Files

- app.py: routes and Flask configuration
- models.py: SQLAlchemy models
- wsgi.py: production entry point and database initialization
- requirements.txt: dependencies including Gunicorn
- render.yaml: optional Blueprint
- .python-version: Python runtime selection
- templates/ and static/: original UI assets
