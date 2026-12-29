"""Sign-up, sign-in and the session cookie."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from shoplab.common import db, telemetry
from shoplab.common.passwords import hash_password, verify_password

COOKIE = "shoplab_session"
LIFETIME = timedelta(days=7)

router = APIRouter()


class SignUp(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=200)


class SignIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class User(BaseModel):
    id: str
    email: str
    name: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _start_session(response: Response, user_id: str) -> None:
    token = secrets.token_urlsafe(32)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO sessions VALUES (%s, %s, %s)",
            (_hash(token), user_id, datetime.now(UTC) + LIFETIME),
        )
    # Not "secure": the demo shop runs on plain http://localhost.
    response.set_cookie(
        COOKIE, token, max_age=int(LIFETIME.total_seconds()), httponly=True, samesite="lax"
    )
    telemetry.annotate(user_id=user_id)


def current_user(shoplab_session: Annotated[str | None, Cookie()] = None) -> User:
    if shoplab_session:
        with db.transaction() as conn:
            row = conn.execute(
                """SELECT u.id, u.email, u.name FROM sessions s JOIN users u ON u.id = s.user_id
                   WHERE s.token_hash = %s AND s.expires_at > now()""",
                (_hash(shoplab_session),),
            ).fetchone()
        if row:
            telemetry.annotate(user_id=row["id"])
            return User(**row)
    raise HTTPException(401, "Please sign in.")


CurrentUser = Annotated[User, Depends(current_user)]


@router.post("/users", status_code=201)
def sign_up(body: SignUp, response: Response) -> User:
    user = User(id=f"u_{uuid.uuid4().hex[:12]}", email=body.email.lower(), name=body.name.strip())
    if not user.name:
        raise HTTPException(422, "Please enter your name.")
    # ON CONFLICT rather than catching the error: PostgreSQL puts the email address in the
    # error text, and the failed query's span would carry it into Tempo.
    with db.transaction() as conn:
        created = conn.execute(
            """INSERT INTO users (id, email, name, password_hash) VALUES (%s, %s, %s, %s)
               ON CONFLICT (email) DO NOTHING RETURNING id""",
            (user.id, user.email, user.name, hash_password(body.password)),
        ).fetchone()
    if not created:
        raise HTTPException(409, "An account with this email already exists.")
    _start_session(response, user.id)
    return user


@router.post("/sessions")
def sign_in(body: SignIn, response: Response) -> User:
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT id, email, name, password_hash FROM users WHERE email = %s",
            (body.email.lower(),),
        ).fetchone()
    if not row or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Wrong email or password.")
    _start_session(response, row["id"])
    return User(id=row["id"], email=row["email"], name=row["name"])


@router.delete("/sessions", status_code=204)
def sign_out(response: Response, shoplab_session: Annotated[str | None, Cookie()] = None) -> None:
    if shoplab_session:
        with db.transaction() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = %s", (_hash(shoplab_session),))
    response.delete_cookie(COOKIE)


@router.get("/users/me")
def me(user: CurrentUser) -> User:
    return user
