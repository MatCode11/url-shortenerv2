import secrets
import string

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import auth
from app.database import get_db
from app.deps import get_current_user
from app.models import Click, Link, User
from app.schemas import DayCount, LinkCreate, LinkCreated, LinkOut, LinkStats, ReferrerCount

app = FastAPI(title="URL Shortener API")
app.include_router(auth.router)

ALPHABET = string.ascii_letters + string.digits
CODE_LENGTH = 6
MAX_ATTEMPTS = 5


def generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/links", response_model=LinkCreated, status_code=201)
def create_link(
    payload: LinkCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    for _ in range(MAX_ATTEMPTS):
        link = Link(short_code=generate_code(), long_url=str(payload.long_url), owner_id=user.id)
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


@app.get("/links", response_model=list[LinkOut])
def list_links(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = select(Link).where(Link.owner_id == user.id).order_by(Link.id.desc())
    return db.scalars(query.limit(limit).offset(offset)).all()


@app.get("/links/{short_code}/stats", response_model=LinkStats)
def link_stats(
    short_code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    link = db.scalar(select(Link).where(Link.short_code == short_code, Link.owner_id == user.id))
    if link is None:
        raise HTTPException(status_code=404, detail="Unknown short code")

    total = db.scalar(select(func.count(Click.id)).where(Click.link_id == link.id))

    day = func.date(Click.clicked_at)
    per_day = db.execute(
        select(day, func.count(Click.id)).where(Click.link_id == link.id).group_by(day).order_by(day)
    ).all()

    clicks = func.count(Click.id)
    referrers = db.execute(
        select(Click.referrer, clicks)
        .where(Click.link_id == link.id, Click.referrer.is_not(None))
        .group_by(Click.referrer)
        .order_by(clicks.desc())
        .limit(5)
    ).all()

    return LinkStats(
        short_code=link.short_code,
        long_url=link.long_url,
        total_clicks=total,
        clicks_per_day=[DayCount(day=d, clicks=c) for d, c in per_day],
        top_referrers=[ReferrerCount(referrer=r, clicks=c) for r, c in referrers],
    )


# Keep this route last: "/{short_code}" matches almost any path.
@app.get("/{short_code}")
def redirect(short_code: str, request: Request, db: Session = Depends(get_db)):
    link = db.scalar(select(Link).where(Link.short_code == short_code))
    if link is None:
        raise HTTPException(status_code=404, detail="Unknown short code")
    db.add(
        Click(
            link_id=link.id,
            referrer=request.headers.get("referer"),
            user_agent=request.headers.get("user-agent", "")[:512] or None,
        )
    )
    db.commit()
    return RedirectResponse(link.long_url, status_code=302)
