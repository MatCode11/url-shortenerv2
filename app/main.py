import secrets
import string

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.database import Base, engine, get_db
from app.models import Link
from app.schemas import LinkCreate, LinkCreated

Base.metadata.create_all(bind=engine)

app = FastAPI(title="URL Shortener API")

ALPHABET = string.ascii_letters + string.digits
CODE_LENGTH = 6
MAX_ATTEMPTS = 5


def generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/links", response_model=LinkCreated, status_code=201)
def create_link(payload: LinkCreate, request: Request, db: Session = Depends(get_db)):
    for _ in range(MAX_ATTEMPTS):
        link = Link(short_code=generate_code(), long_url=str(payload.long_url))
        db.add(link)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # duplicate code: reset the session and try a new one
            continue
        db.refresh(link)
        return LinkCreated(
            short_code=link.short_code,
            long_url=link.long_url,
            created_at=link.created_at,
            short_url=f"{request.base_url}{link.short_code}",
        )
    raise HTTPException(status_code=503, detail="Could not generate a unique code, try again")


# Keep this route last: "/{short_code}" matches almost any path.
@app.get("/{short_code}")
def redirect(short_code: str, db: Session = Depends(get_db)):
    link = db.scalar(select(Link).where(Link.short_code == short_code))
    if link is None:
        raise HTTPException(status_code=404, detail="Unknown short code")
    return RedirectResponse(link.long_url, status_code=302)
