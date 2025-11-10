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
1. Push this folder to a Git repo (GitHub/GitLab/Bitbucket).
2. In Render, create a new Web Service.
3. Select the repo. Render will detect `Dockerfile` via `render.yaml`.
4. Environment: Docker. Plan: Free.
5. Add env var (auto from render.yaml):
   - JOBBOARD_SECRET_KEY (auto-generated; you can override)
6. Deploy. After build, Render provides a public URL.

## Dependencies
- FastAPI, Uvicorn
- SQLAlchemy, Jinja2, python-multipart
- PyPDF2, python-docx
- bcrypt, itsdangerous
