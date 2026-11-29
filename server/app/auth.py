import os
import warnings
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlmodel import Session

from app.database import get_session
from app.models import Usuario


_CLAVE_DESARROLLO = "local-development-key-change-me-32"
SECRET_KEY = os.getenv("TEAMSYNC_SECRET_KEY", _CLAVE_DESARROLLO)
if SECRET_KEY == _CLAVE_DESARROLLO:
    if os.getenv("TEAMSYNC_ENV", "").lower() in ("produccion", "production"):
        # Con la clave de ejemplo cualquiera podría firmar tokens válidos.
        raise RuntimeError("Define TEAMSYNC_SECRET_KEY antes de ejecutar TeamSync en producción")
    warnings.warn("TeamSync usa la clave JWT de desarrollo; define TEAMSYNC_SECRET_KEY al desplegar", stacklevel=1)
elif len(SECRET_KEY) < 32:
    raise RuntimeError("TEAMSYNC_SECRET_KEY debe tener al menos 32 caracteres")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60
password_hash = PasswordHash.recommended()
bearer_scheme = HTTPBearer()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)


def create_access_token(user_id: int) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode({"sub": str(user_id), "exp": expires_at}, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
    session: Annotated[Session, Depends(get_session)],
) -> Usuario:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales de autenticación inválidas",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        subject = payload.get("sub")
        user_id = int(subject)
    except (jwt.PyJWTError, TypeError, ValueError):
        raise unauthorized from None

    user = session.get(Usuario, user_id)
    if user is None or not user.activo:
        raise unauthorized
    return user


CurrentUser = Annotated[Usuario, Depends(get_current_user)]
SessionDep = Annotated[Session, Depends(get_session)]
