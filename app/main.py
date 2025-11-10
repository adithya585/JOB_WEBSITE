from typing import List

from fastapi import FastAPI, Request, Depends, Form, UploadFile, File, Response
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware
import os
import uuid
import bcrypt

from .db import SessionLocal, engine, Base
from .models import Company, Job, ResumeUpload, User, CompanyUser, JobView, JobViewAudit, JobLike, CompanyProfile, CompanyPhoto
from .services.resume_parser import extract_text
from .services.matching import rank_jobs

app = FastAPI(title="Job Board")

# Create tables
Base.metadata.create_all(bind=engine)


@app.get("/health", response_class=PlainTextResponse)
async def health():
    return "ok"

# Static and Templates
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Sessions
SECRET_KEY = os.getenv("JOBBOARD_SECRET_KEY", "dev-secret-change-me")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="lax")


# Dependency

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except Exception:
        return False

def get_current_user(db: Session, request: Request) -> User | None:
    uid = request.session.get("user_id")
    if not uid:
        return None
    return db.query(User).filter(User.id == uid).first()

def get_role(request: Request, db: Session | None = None) -> str:
    if db is not None:
        u = get_current_user(db, request)
        if u:
            return u.role or "viewer"
    role = request.cookies.get("role", "viewer")
    return role if role in {"poster", "viewer"} else "viewer"


def get_or_create_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not token:
        token = os.urandom(16).hex()
        request.session["csrf_token"] = token
    return token

def verify_csrf(request: Request, token_from_form: str) -> bool:
    return token_from_form and token_from_form == request.session.get("csrf_token")


@app.get("/set-role/{role}")
async def set_role(role: str, request: Request, db: Session = Depends(get_db)):
    role_value = role if role in {"poster", "viewer"} else "viewer"
    resp = RedirectResponse(url="/", status_code=303)
    user = get_current_user(db, request)
    if user:
        user.role = role_value
        db.add(user)
        db.commit()
    else:
        resp.set_cookie(key="role", value=role_value, httponly=False, samesite="lax")
    return resp


# Auth: Register
@app.get("/register", response_class=HTMLResponse)
async def register_get(request: Request):
    csrf_token = get_or_create_csrf_token(request)
    return templates.TemplateResponse("register.html", {"request": request, "csrf_token": csrf_token})


@app.post("/register")
async def register_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("viewer"),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/register?error=csrf", status_code=303)
    role_val = role if role in {"poster", "viewer"} else "viewer"
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        return RedirectResponse(url="/login?error=exists", status_code=303)
    user = User(email=email, password_hash=hash_password(password), role=role_val)
    db.add(user)
    db.commit()
    db.refresh(user)
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)


# Auth: Login/Logout
@app.get("/login", response_class=HTMLResponse)
async def login_get(request: Request):
    csrf_token = get_or_create_csrf_token(request)
    return templates.TemplateResponse("login.html", {"request": request, "csrf_token": csrf_token})


@app.post("/login")
async def login_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/login?error=csrf", status_code=303)
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.password_hash):
        return RedirectResponse(url="/login?error=1", status_code=303)
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


@app.get("/", response_class=HTMLResponse)
async def home(request: Request, db: Session = Depends(get_db)):
    jobs_count = db.query(Job).count()
    role = get_role(request, db)
    user = get_current_user(db, request)
    companies = []
    if role != "poster":
        # Show companies (people who post jobs) with number of jobs
        from sqlalchemy import func
        rows = (
            db.query(Company.id, Company.name, Company.email, func.count(Job.id))
            .join(Job, Job.company_id == Company.id)
            .group_by(Company.id)
            .order_by(func.count(Job.id).desc(), Company.name.asc())
            .all()
        )
        companies = [
            {"id": r[0], "name": r[1], "email": r[2], "total_jobs": r[3]}
            for r in rows
        ]
    return templates.TemplateResponse(
        "index.html",
        {"request": request, "jobs_count": jobs_count, "role": role, "user": user, "companies": companies},
    )


@app.get("/company/jobs/new", response_class=HTMLResponse)
async def company_new_job(request: Request, db: Session = Depends(get_db)):
    role = get_role(request, db)
    if role != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    user = get_current_user(db, request)
    csrf_token = get_or_create_csrf_token(request)
    companies = []
    if user:
        # companies where user is owner or member
        owned = db.query(Company).filter(Company.owner_user_id == user.id)
        member_company_ids = [cu.company_id for cu in db.query(CompanyUser).filter(CompanyUser.user_id == user.id).all()]
        member = db.query(Company).filter(Company.id.in_(member_company_ids)) if member_company_ids else db.query(Company).filter(Company.id == -1)
        companies = owned.union(member).order_by(Company.name.asc()).all()
    return templates.TemplateResponse("company_new_job.html", {"request": request, "role": role, "user": user, "csrf_token": csrf_token, "companies": companies})


@app.post("/company/jobs/new")
async def company_create_job(
    request: Request,
    title: str = Form(...),
    location: str = Form("") ,
    job_type: str = Form("") ,
    skills: str = Form("") ,
    description: str = Form("") ,
    company_id: int = Form(...),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    # Guard: only posters can create jobs
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/company/jobs/new?error=csrf", status_code=303)
    # Require a company owned by the current user
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    # company must be owned by user or the user must be a member
    company = (
        db.query(Company)
        .filter(Company.id == company_id)
        .first()
    )
    is_owner = company and company.owner_user_id == user.id
    is_member = False
    if company and not is_owner:
        is_member = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first() is not None
    if not company or not (is_owner or is_member):
        return RedirectResponse(url="/company/register?next=/company/jobs/new", status_code=303)

    job = Job(title=title, location=location, job_type=job_type, skills=skills, description=description, company_id=company.id if company else None)
    db.add(job)
    db.commit()

    return RedirectResponse(url="/company/jobs", status_code=303)


# My Account (poster dashboard)
@app.get("/account", response_class=HTMLResponse)
async def my_account(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    role = get_role(request, db)
    csrf_token = get_or_create_csrf_token(request)
    if role != "poster":
        # Viewer: show liked jobs only
        liked_jobs = (
            db.query(Job)
            .join(JobLike, JobLike.job_id == Job.id)
            .filter(JobLike.user_id == user.id)
            .order_by(Job.id.desc())
            .all()
        )
        return templates.TemplateResponse(
            "account.html",
            {"request": request, "role": role, "user": user, "csrf_token": csrf_token, "liked_jobs": liked_jobs},
        )
    else:
        # Poster: companies and managed jobs with insights
        companies = db.query(Company).filter(Company.owner_user_id == user.id).order_by(Company.name.asc()).all()
        jobs = (
            db.query(Job)
            .join(Company, isouter=True)
            .filter(Company.owner_user_id == user.id)
            .order_by(Job.id.desc())
            .all()
        )

        # Preload resume uploads (students)
        resumes = db.query(ResumeUpload).all()

        # Compute views per job
        from sqlalchemy import func
        views_rows = (
            db.query(JobView.job_id, func.count(JobView.id))
            .group_by(JobView.job_id)
            .all()
        )
        views_map = {jid: cnt for jid, cnt in views_rows}

        # Build rows with top students per job (by matching score)
        job_rows = []
        for j in jobs:
            # rank students (resume uploads) for this job
            ranked = []
            for r in resumes:
                score = rank_jobs(r.text or "", [{
                    "id": j.id,
                    "title": j.title,
                    "skills": j.skills or "",
                    "description": j.description or "",
                }])[0][1]
                if score > 0:
                    ranked.append({"id": r.id, "filename": r.filename, "score": score})
            ranked.sort(key=lambda x: x["score"], reverse=True)
            top_students = ranked[:3]
            job_rows.append({
                "job": j,
                "views": views_map.get(j.id, 0),
                "top_students": top_students,
            })
        return templates.TemplateResponse(
          "account.html",
          {"request": request, "role": role, "user": user, "csrf_token": csrf_token, "companies": companies, "jobs": jobs, "job_rows": job_rows},
        )

@app.post("/jobs/{job_id}/like")
async def like_job(job_id: int, request: Request, csrf_token: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url=f"/jobs/{job_id}?error=csrf", status_code=303)
    exists = db.query(JobLike).filter(JobLike.user_id == user.id, JobLike.job_id == job_id).first()
    if not exists:
        db.add(JobLike(user_id=user.id, job_id=job_id))
        db.commit()
    referer = request.headers.get("referer") or "/"
    return RedirectResponse(url=referer, status_code=303)

@app.post("/jobs/{job_id}/unlike")
async def unlike_job(job_id: int, request: Request, csrf_token: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url=f"/jobs/{job_id}?error=csrf", status_code=303)
    row = db.query(JobLike).filter(JobLike.user_id == user.id, JobLike.job_id == job_id).first()
    if row:
        db.delete(row)
        db.commit()
    referer = request.headers.get("referer") or "/"
    return RedirectResponse(url=referer, status_code=303)


@app.get("/company/jobs", response_class=HTMLResponse)
async def company_jobs(request: Request, db: Session = Depends(get_db)):
    role = get_role(request, db)
    user = get_current_user(db, request)
    # Optional company filter
    company_id_str = request.query_params.get("company_id")
    company_obj = None
    if company_id_str and company_id_str.isdigit():
        cid = int(company_id_str)
        company_obj = db.query(Company).filter(Company.id == cid).first()
        jobs: List[Job] = (
            db.query(Job)
            .join(Company, isouter=True)
            .filter(Job.company_id == cid)
            .order_by(Job.id.desc())
            .all()
        )
    else:
        if role == "poster" and user:
            # jobs for companies owned by or where the user is a member
            member_company_ids = [cu.company_id for cu in db.query(CompanyUser).filter(CompanyUser.user_id == user.id).all()]
            jobs: List[Job] = (
                db.query(Job)
                .join(Company, isouter=True)
                .filter((Company.owner_user_id == user.id) | (Company.id.in_(member_company_ids)))
                .order_by(Job.id.desc())
                .all()
            )
        else:
            jobs: List[Job] = db.query(Job).order_by(Job.id.desc()).all()
    csrf_token = get_or_create_csrf_token(request)
    return templates.TemplateResponse("company_jobs.html", {"request": request, "jobs": jobs, "role": role, "user": user, "csrf_token": csrf_token, "company": company_obj})


# Company detail page: show company info and its jobs
@app.get("/companies/{company_id}", response_class=HTMLResponse)
async def company_detail(company_id: int, request: Request, db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return RedirectResponse(url="/company/jobs", status_code=303)
    jobs: List[Job] = (
        db.query(Job)
        .filter(Job.company_id == company.id)
        .order_by(Job.id.desc())
        .all()
    )
    role = get_role(request, db)
    user = get_current_user(db, request)
    profile = db.query(CompanyProfile).filter(CompanyProfile.company_id == company.id).first()
    photos = db.query(CompanyPhoto).filter(CompanyPhoto.company_id == company.id).order_by(CompanyPhoto.created_at.desc()).all()
    return templates.TemplateResponse(
        "company_detail.html",
        {"request": request, "role": role, "user": user, "company": company, "jobs": jobs, "profile": profile, "photos": photos},
    )


# Edit company profile (poster-only, owner or member)
@app.get("/companies/{company_id}/edit", response_class=HTMLResponse)
async def company_edit_get(company_id: int, request: Request, db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return RedirectResponse(url="/company/jobs", status_code=303)
    is_owner = company.owner_user_id == user.id
    is_member = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first() is not None
    if not (is_owner or is_member):
        return RedirectResponse(url="/account?error=forbidden", status_code=303)
    profile = db.query(CompanyProfile).filter(CompanyProfile.company_id == company.id).first()
    csrf_token = get_or_create_csrf_token(request)
    role = get_role(request, db)
    return templates.TemplateResponse(
        "company_edit.html",
        {"request": request, "role": role, "user": user, "company": company, "profile": profile, "csrf_token": csrf_token, "photos": db.query(CompanyPhoto).filter(CompanyPhoto.company_id == company.id).order_by(CompanyPhoto.created_at.desc()).all()},
    )


@app.post("/companies/{company_id}/edit")
async def company_edit_post(
    company_id: int,
    request: Request,
    description: str = Form(""),
    csrf_token: str = Form(...),
    photos: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url=f"/companies/{company_id}/edit?error=csrf", status_code=303)
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return RedirectResponse(url="/company/jobs", status_code=303)
    is_owner = company.owner_user_id == user.id
    is_member = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first() is not None
    if not (is_owner or is_member):
        return RedirectResponse(url="/account?error=forbidden", status_code=303)

    # Upsert profile
    profile = db.query(CompanyProfile).filter(CompanyProfile.company_id == company.id).first()
    if not profile:
        profile = CompanyProfile(company_id=company.id, description=description)
    else:
        profile.description = description
    db.add(profile)
    db.commit()
    db.refresh(profile)

    # Handle photo uploads with constraints
    MAX_PER_COMPANY = 12
    MAX_FILE_BYTES = 5 * 1024 * 1024  # 5MB
    existing_count = db.query(CompanyPhoto).filter(CompanyPhoto.company_id == company.id).count()
    remaining = max(0, MAX_PER_COMPANY - existing_count)
    upload_root = os.path.join("static", "uploads", f"company_{company.id}")
    os.makedirs(upload_root, exist_ok=True)
    max_reached = False
    for file in photos or []:
        if remaining <= 0:
            max_reached = True
            break
        if not file.filename:
            continue
        name = file.filename.replace("\\", "/").split("/")[-1]
        lower = name.lower()
        if not any(lower.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".gif", ".webp"]):
            continue
        content = await file.read()
        if len(content) > MAX_FILE_BYTES:
            continue
        ext = "." + lower.split(".")[-1]
        unique = f"{uuid.uuid4().hex}{ext}"
        dest_path = os.path.join(upload_root, unique)
        with open(dest_path, "wb") as f:
            f.write(content)
        rel_path = "/".join(["uploads", f"company_{company.id}", unique])
        db.add(CompanyPhoto(company_id=company.id, filename=rel_path))
        remaining -= 1
    db.commit()

    target_url = f"/companies/{company.id}"
    if max_reached:
        target_url += "?max_photos=1"
    return RedirectResponse(url=target_url, status_code=303)


@app.post("/companies/{company_id}/photos/{photo_id}/delete")
async def delete_company_photo(company_id: int, photo_id: int, request: Request, csrf_token: str = Form(...), db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url=f"/companies/{company_id}/edit?error=csrf", status_code=303)
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return RedirectResponse(url="/company/jobs", status_code=303)
    is_owner = company.owner_user_id == user.id
    is_member = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first() is not None
    if not (is_owner or is_member):
        return RedirectResponse(url="/account?error=forbidden", status_code=303)
    photo = db.query(CompanyPhoto).filter(CompanyPhoto.id == photo_id, CompanyPhoto.company_id == company.id).first()
    if photo:
        # remove file from disk
        disk_path = os.path.join("static", photo.filename)
        try:
            if os.path.exists(disk_path):
                os.remove(disk_path)
        except Exception:
            pass
        db.delete(photo)
        db.commit()
    return RedirectResponse(url=f"/companies/{company.id}/edit?deleted=1", status_code=303)


@app.get("/student/upload", response_class=HTMLResponse)
async def student_upload(request: Request, db: Session = Depends(get_db)):
    role = get_role(request, db)
    user = get_current_user(db, request)
    csrf_token = get_or_create_csrf_token(request)
    return templates.TemplateResponse("student_upload.html", {"request": request, "role": role, "user": user, "csrf_token": csrf_token})


@app.post("/student/upload", response_class=HTMLResponse)
async def student_upload_post(request: Request, file: UploadFile = File(...), csrf_token: str = Form(...), db: Session = Depends(get_db)):
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/student/upload?error=csrf", status_code=303)
    content = await file.read()
    text = extract_text(content, filename=file.filename, content_type=file.content_type)

    # store upload record (optional)
    record = ResumeUpload(filename=file.filename, text=text)
    db.add(record)
    db.commit()

    # fetch jobs and rank
    jobs = [
        {
            "id": j.id,
            "title": j.title,
            "location": j.location,
            "job_type": j.job_type,
            "skills": j.skills or "",
            "description": j.description or "",
            "company": (j.company.name if j.company else None),
        }
        for j in db.query(Job).all()
    ]

    ranked = rank_jobs(text, jobs)

    role = get_role(request, db)
    user = get_current_user(db, request)
    return templates.TemplateResponse(
        "student_results.html",
        {
            "request": request,
            "filename": file.filename,
            "results": ranked,
            "total": len(jobs),
            "role": role,
            "user": user,
        },
    )


# Job detail page
@app.get("/jobs/{job_id}", response_class=HTMLResponse)
async def job_detail(job_id: int, request: Request, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        return RedirectResponse(url="/company/jobs", status_code=303)
    role = get_role(request, db)
    user = get_current_user(db, request)
    csrf_token = get_or_create_csrf_token(request)
    # Track a view
    try:
        db.add(JobView(job_id=job.id))
        # also audit with viewer profile if available
        viewer_user_id = user.id if user else None
        viewer_email = user.email if user else None
        db.add(JobViewAudit(job_id=job.id, viewer_user_id=viewer_user_id, viewer_email=viewer_email))
        db.commit()
    except Exception:
        db.rollback()
    return templates.TemplateResponse("job_detail.html", {"request": request, "job": job, "role": role, "user": user, "csrf_token": csrf_token})


# Account: job views list (owned jobs only)
@app.get("/account/jobs/{job_id}/views", response_class=HTMLResponse)
async def account_job_views(job_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    # ensure ownership
    job = (
        db.query(Job)
        .join(Company, isouter=True)
        .filter(Job.id == job_id, Company.owner_user_id == user.id)
        .first()
    )
    if not job:
        return RedirectResponse(url="/account?error=forbidden", status_code=303)
    audits = (
        db.query(JobViewAudit)
        .filter(JobViewAudit.job_id == job.id)
        .order_by(JobViewAudit.created_at.desc())
        .all()
    )
    role = get_role(request, db)
    csrf_token = get_or_create_csrf_token(request)
    return templates.TemplateResponse(
        "account_job_views.html",
        {"request": request, "role": role, "user": user, "csrf_token": csrf_token, "job": job, "audits": audits},
    )


# Account: best students list for a job (owned jobs only)
@app.get("/account/jobs/{job_id}/best_students", response_class=HTMLResponse)
async def account_job_best_students(job_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    job = (
        db.query(Job)
        .join(Company, isouter=True)
        .filter(Job.id == job_id, Company.owner_user_id == user.id)
        .first()
    )
    if not job:
        return RedirectResponse(url="/account?error=forbidden", status_code=303)
    resumes = db.query(ResumeUpload).all()
    # score all resumes for this job
    scored = []
    for r in resumes:
        score = rank_jobs(r.text or "", [{
            "id": job.id,
            "title": job.title,
            "skills": job.skills or "",
            "description": job.description or "",
        }])[0][1]
        if score > 0:
            scored.append({"id": r.id, "filename": r.filename, "score": score})
    scored.sort(key=lambda x: x["score"], reverse=True)
    role = get_role(request, db)
    csrf_token = get_or_create_csrf_token(request)
    return templates.TemplateResponse(
        "account_job_students.html",
        {"request": request, "role": role, "user": user, "csrf_token": csrf_token, "job": job, "students": scored},
    )


# Account: view a student's resume (text) and allow download
@app.get("/account/resumes/{resume_id}", response_class=HTMLResponse)
async def account_view_resume(resume_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    resume = db.query(ResumeUpload).filter(ResumeUpload.id == resume_id).first()
    if not resume:
        return RedirectResponse(url="/account?error=resume_not_found", status_code=303)
    role = get_role(request, db)
    return templates.TemplateResponse(
        "account_resume_view.html",
        {"request": request, "role": role, "user": user, "resume": resume},
    )


@app.get("/account/resumes/{resume_id}/download")
async def account_download_resume(resume_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    resume = db.query(ResumeUpload).filter(ResumeUpload.id == resume_id).first()
    if not resume:
        return RedirectResponse(url="/account?error=resume_not_found", status_code=303)
    filename = (resume.filename or f"resume_{resume.id}.txt").replace('"', '')
    headers = {"Content-Disposition": f"attachment; filename=\"{filename}\""}
    return Response(content=(resume.text or ""), media_type="text/plain", headers=headers)


# Edit job (poster only)
@app.get("/company/jobs/{job_id}/edit", response_class=HTMLResponse)
async def edit_job_get(job_id: int, request: Request, db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    user = get_current_user(db, request)
    # allow if owner or member
    job = db.query(Job).join(Company, isouter=True).filter(Job.id == job_id).first()
    if job and user:
        is_owner = job.company and job.company.owner_user_id == user.id
        is_member = False
        if job.company and not is_owner:
            is_member = db.query(CompanyUser).filter(CompanyUser.company_id == job.company.id, CompanyUser.user_id == user.id).first() is not None
        if not (is_owner or is_member):
            job = None
    if not job:
        return RedirectResponse(url="/company/jobs", status_code=303)
    csrf_token = get_or_create_csrf_token(request)
    role = get_role(request, db)
    user = get_current_user(db, request)
    return templates.TemplateResponse("job_edit.html", {"request": request, "job": job, "role": role, "user": user, "csrf_token": csrf_token})


@app.post("/company/jobs/{job_id}/edit")
async def edit_job_post(
    job_id: int,
    request: Request,
    title: str = Form(...),
    location: str = Form(""),
    job_type: str = Form(""),
    skills: str = Form(""),
    description: str = Form(""),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url=f"/company/jobs/{job_id}/edit?error=csrf", status_code=303)
    user = get_current_user(db, request)
    job = (
        db.query(Job)
        .join(Company, isouter=True)
        .filter(Job.id == job_id, Company.owner_user_id == (user.id if user else None))
        .first()
    )
    if not job:
        return RedirectResponse(url="/company/jobs", status_code=303)
    job.title = title
    job.location = location
    job.job_type = job_type
    job.skills = skills
    job.description = description
    db.add(job)
    db.commit()
    return RedirectResponse(url=f"/jobs/{job.id}", status_code=303)


# Company Registration (poster only)
@app.get("/company/register", response_class=HTMLResponse)
async def company_register_get(request: Request, db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    csrf_token = get_or_create_csrf_token(request)
    role = get_role(request, db)
    user = get_current_user(db, request)
    return templates.TemplateResponse("company_register.html", {"request": request, "role": role, "user": user, "csrf_token": csrf_token})


@app.post("/company/register")
async def company_register_post(
    request: Request,
    name: str = Form(...),
    email: str = Form(""),
    csrf_token: str = Form(...),
    next: str = Form(""),
    db: Session = Depends(get_db),
):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/company/register?error=csrf", status_code=303)
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    existing = db.query(Company).filter(Company.name == name).first()
    if existing:
        return RedirectResponse(url="/company/register?error=exists", status_code=303)
    company = Company(name=name, email=email, owner_user_id=user.id)
    db.add(company)
    db.commit()
    if next:
        return RedirectResponse(url=next, status_code=303)
    return RedirectResponse(url="/company/jobs/new", status_code=303)


@app.post("/company/jobs/{job_id}/delete")
async def delete_job(job_id: int, request: Request, csrf_token: str = Form(...), db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/company/jobs?error=csrf", status_code=303)
    user = get_current_user(db, request)
    job = db.query(Job).join(Company, isouter=True).filter(Job.id == job_id).first()
    if job and user:
        is_owner = job.company and job.company.owner_user_id == user.id
        is_member = False
        if job.company and not is_owner:
            is_member = db.query(CompanyUser).filter(CompanyUser.company_id == job.company.id, CompanyUser.user_id == user.id).first() is not None
        if not (is_owner or is_member):
            job = None
    if job:
        db.delete(job)
        db.commit()
    return RedirectResponse(url="/company/jobs", status_code=303)


# Admin: manage companies (owner and members)
@app.get("/admin/companies", response_class=HTMLResponse)
async def admin_companies(request: Request, db: Session = Depends(get_db)):
    role = get_role(request, db)
    if role != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    user = get_current_user(db, request)
    csrf_token = get_or_create_csrf_token(request)
    companies = db.query(Company).order_by(Company.name.asc()).all()
    # preload memberships
    memberships = {}
    for c in companies:
        members = (
            db.query(CompanyUser).join(User, CompanyUser.user_id == User.id).filter(CompanyUser.company_id == c.id).all()
        )
        memberships[c.id] = [m.user for m in members]
    return templates.TemplateResponse("admin_companies.html", {"request": request, "role": role, "user": user, "csrf_token": csrf_token, "companies": companies, "memberships": memberships})


@app.post("/admin/companies/{company_id}/set_owner")
async def admin_set_owner(company_id: int, request: Request, owner_email: str = Form(...), csrf_token: str = Form(...), db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/admin/companies?error=csrf", status_code=303)
    company = db.query(Company).filter(Company.id == company_id).first()
    user = db.query(User).filter(User.email == owner_email).first()
    if company and user:
        company.owner_user_id = user.id
        db.add(company)
        # ensure owner is also a member
        exists = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first()
        if not exists:
            db.add(CompanyUser(company_id=company.id, user_id=user.id))
        db.commit()
    return RedirectResponse(url="/admin/companies", status_code=303)


# Join a company by name (adds membership)
@app.post("/account/join_company")
async def account_join_company(request: Request, company_name: str = Form(...), csrf_token: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/account?error=csrf", status_code=303)
    company = db.query(Company).filter(Company.name == company_name).first()
    if not company:
        return RedirectResponse(url="/account?error=company_not_found", status_code=303)
    exists = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first()
    if not exists:
        db.add(CompanyUser(company_id=company.id, user_id=user.id))
        db.commit()
    return RedirectResponse(url="/account?joined=1", status_code=303)


# Request ownership: if company has no owner, assign to current user
@app.post("/account/request_ownership")
async def account_request_ownership(request: Request, company_name: str = Form(...), csrf_token: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(db, request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/account?error=csrf", status_code=303)
    company = db.query(Company).filter(Company.name == company_name).first()
    if not company:
        return RedirectResponse(url="/account?error=company_not_found", status_code=303)
    if company.owner_user_id is None:
        company.owner_user_id = user.id
        db.add(company)
        # ensure membership as well
        exists = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first()
        if not exists:
            db.add(CompanyUser(company_id=company.id, user_id=user.id))
        db.commit()
        return RedirectResponse(url="/account?ownership_granted=1", status_code=303)
    return RedirectResponse(url="/account?error=owner_exists", status_code=303)


@app.post("/admin/companies/{company_id}/add_member")
async def admin_add_member(company_id: int, request: Request, member_email: str = Form(...), csrf_token: str = Form(...), db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/admin/companies?error=csrf", status_code=303)
    company = db.query(Company).filter(Company.id == company_id).first()
    user = db.query(User).filter(User.email == member_email).first()
    if company and user:
        exists = db.query(CompanyUser).filter(CompanyUser.company_id == company.id, CompanyUser.user_id == user.id).first()
        if not exists:
            db.add(CompanyUser(company_id=company.id, user_id=user.id))
            db.commit()
    return RedirectResponse(url="/admin/companies", status_code=303)


@app.post("/admin/companies/{company_id}/remove_member")
async def admin_remove_member(company_id: int, request: Request, member_user_id: int = Form(...), csrf_token: str = Form(...), db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/admin/companies?error=csrf", status_code=303)
    row = db.query(CompanyUser).filter(CompanyUser.company_id == company_id, CompanyUser.user_id == member_user_id).first()
    if row:
        db.delete(row)
        db.commit()
    return RedirectResponse(url="/admin/companies", status_code=303)


@app.post("/admin/companies/{company_id}/delete")
async def admin_delete_company(company_id: int, request: Request, csrf_token: str = Form(...), db: Session = Depends(get_db)):
    if get_role(request, db) != "poster":
        return RedirectResponse(url="/?forbidden=1", status_code=303)
    if not verify_csrf(request, csrf_token):
        return RedirectResponse(url="/admin/companies?error=csrf", status_code=303)
    company = db.query(Company).filter(Company.id == company_id).first()
    if company:
        # delete related jobs
        db.query(Job).filter(Job.company_id == company.id).delete(synchronize_session=False)
        # delete memberships
        db.query(CompanyUser).filter(CompanyUser.company_id == company.id).delete(synchronize_session=False)
        db.delete(company)
        db.commit()
    return RedirectResponse(url="/admin/companies", status_code=303)
