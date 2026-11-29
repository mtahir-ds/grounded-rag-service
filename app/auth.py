"""Signup, login and JWT access tokens. Passwords are stored as bcrypt hashes."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.config import Settings, get_settings
from app.errors import ServiceUnavailableError, UnauthorizedError, UsernameTakenError
from app.schemas import Credentials, TokenResponse, UserRecord, UserResponse
from app.services.vector_store import VectorStore

MIN_SECRET_LENGTH = 32


def _user_id(username: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"user:{username.lower()}"))


class AuthService:
    """Manage accounts and tokens."""

    def __init__(self, store: VectorStore, settings: Settings | None = None) -> None:
        self._store = store
        self._settings = settings or get_settings()
        self._signup_lock = asyncio.Lock()
        # Checked when a user is unknown, so both cases take the same time.
        self._dummy_hash = bcrypt.hashpw(b"placeholder", bcrypt.gensalt())

    async def signup(self, credentials: Credentials) -> UserResponse:
        """Create an account."""
        await self._store.ensure_collections()
        user_id = _user_id(credentials.username)
        async with self._signup_lock:
            if await self._store.get_user(user_id):
                raise UsernameTakenError()
            hashed = await asyncio.to_thread(
                bcrypt.hashpw, credentials.password.encode(), bcrypt.gensalt()
            )
            await self._store.save_user(
                UserRecord(user_id=user_id, username=credentials.username, password_hash=hashed.decode())
            )
        return UserResponse(user_id=user_id, username=credentials.username)

    async def login(self, credentials: Credentials) -> TokenResponse:
        """Verify the password and issue an access token."""
        await self._store.ensure_collections()
        user = await self._store.get_user(_user_id(credentials.username))
        stored = user.password_hash.encode() if user else self._dummy_hash
        matches = await asyncio.to_thread(bcrypt.checkpw, credentials.password.encode(), stored)
        if not user or not matches:
            raise UnauthorizedError("Incorrect username or password.")
        lifetime = timedelta(minutes=self._settings.access_token_minutes)
        now = datetime.now(UTC)
        token = jwt.encode(
            {"sub": user.user_id, "iat": now, "exp": now + lifetime},
            self._secret(),
            algorithm=self._settings.jwt_algorithm,
        )
        return TokenResponse(access_token=token, expires_in=int(lifetime.total_seconds()))

    def verify(self, token: str) -> str:
        """Return the user id carried by a valid token."""
        try:
            claims = jwt.decode(
                token,
                self._secret(),
                algorithms=[self._settings.jwt_algorithm],
                options={"require": ["sub", "exp"]},
            )
        except jwt.PyJWTError as error:
            raise UnauthorizedError("The access token is invalid or expired.") from error
        return str(claims["sub"])

    def _secret(self) -> str:
        secret = self._settings.jwt_secret.get_secret_value()
        if len(secret) < MIN_SECRET_LENGTH:
            raise ServiceUnavailableError("Authentication is not configured.")
        return secret
