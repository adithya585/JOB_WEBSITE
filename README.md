# Job Board

FastAPI app with email auth, roles (poster/viewer), Bootstrap UI, bcrypt hashing and CSRF.

## Local Dev

1. Create venv and install deps
```
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```
2. Run server
```
.\.venv\Scripts\python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
3. Visit http://127.0.0.1:8000

## Roles
- Viewer: can browse jobs and upload resume
- Poster: can create jobs

Switch role (if logged in, updates your user role):
- /set-role/poster
- /set-role/viewer

## Auth
- Register: /register
- Login: /login
- Logout: /logout

Passwords are hashed with bcrypt. Set a strong session secret key:
- JOBBOARD_SECRET_KEY

## CSRF
Protected forms: register, login, post job, upload resume. Templates inject `csrf_token`.

## Docker
Build and run locally:
```
docker build -t jobboard:latest .
docker run -p 8000:8000 -e JOBBOARD_SECRET_KEY=change-me jobboard:latest
```

## Deploy to Render
1. Push this folder to GitHub (repo used here: `https://github.com/adithya585/JOB_WEBSITE`).
2. In Render, click New → Web Service.
3. Connect your GitHub and choose the repo. Render will detect `Dockerfile` via `render.yaml`.
4. Settings:
   - Environment: Docker
   - Plan: Free
   - Health Check Path: `/health`
   - Auto deploy: Yes (recommended)
5. Env vars (set automatically from `render.yaml`):
   - `JOBBOARD_SECRET_KEY` (auto-generated; you can override with your own strong value)
6. Persistent uploads (recommended): Add a Persistent Disk in Render so company photos persist across deploys.
   - Mount path: `/opt/render/project/src/static/uploads`
   - Size: e.g., 1–2 GB
7. Click Create Web Service and wait for build. When live, visit the public URL.

## Dependencies
- FastAPI, Uvicorn
- SQLAlchemy, Jinja2, python-multipart
- PyPDF2, python-docx
- bcrypt, itsdangerous
