import re
from typing import List, Tuple

# Very simple keyword-based matching

def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-zA-Z0-9+#\.]+", text.lower())


def score_resume_against_job(resume_text: str, title: str, skills: str, description: str) -> float:
    resume_tokens = set(_tokenize(resume_text))

    job_tokens = set()
    if title:
        job_tokens.update(_tokenize(title))
    if description:
        job_tokens.update(_tokenize(description))
    # skills: comma-separated; treat each as token
    if skills:
        for s in skills.split(','):
            job_tokens.update(_tokenize(s.strip()))

    if not job_tokens:
        return 0.0

    overlap = resume_tokens.intersection(job_tokens)
    # Score = overlap ratio
    return round(len(overlap) / len(job_tokens), 4)


def rank_jobs(resume_text: str, jobs: List[dict]) -> List[Tuple[dict, float]]:
    results: List[Tuple[dict, float]] = []
    for j in jobs:
        score = score_resume_against_job(
            resume_text,
            j.get("title", ""),
            j.get("skills", ""),
            j.get("description", ""),
        )
        results.append((j, score))
    results.sort(key=lambda x: x[1], reverse=True)
    return results
