import os
import threading
import time

from fastapi import APIRouter, HTTPException, status
from sqlmodel import select

from app.auth import CurrentUser, SessionDep, create_access_token, hash_password, verify_password
from app.models import Usuario
from app.schemas import LoginRequest, RegisterRequest, TokenResponse, UsuarioPublic


router = APIRouter(prefix="/auth", tags=["Autenticación"])


def admin_emails() -> set[str]:
    """Correos que se registran como administrador (variable TEAMSYNC_ADMIN_EMAILS)."""
    valor = os.getenv("TEAMSYNC_ADMIN_EMAILS", "admin@teamsync.local")
    return {correo.strip().lower() for correo in valor.split(",") if correo.strip()}


@router.post("/register", response_model=UsuarioPublic, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, session: SessionDep) -> Usuario:
    correo = str(payload.correo).strip().lower()
    existing = session.exec(select(Usuario).where(Usuario.correo == correo)).first()
    if existing:
        raise HTTPException(status_code=409, detail="Ya existe una cuenta con ese correo")

    usuario = Usuario(
        nombre=payload.nombre.strip(),
        correo=correo,
        contrasena_hash=hash_password(payload.contrasena),
        es_admin=correo in admin_emails(),
    )
    session.add(usuario)
    session.commit()
    session.refresh(usuario)
    return usuario


# Freno a quien intenta adivinar contraseñas: tras varios intentos fallidos con el
# mismo correo, se bloquea el inicio de sesión de ese correo por unos minutos.
MAX_INTENTOS = 5
VENTANA_SEGUNDOS = 15 * 60
_fallos: dict[str, list[float]] = {}
_candado = threading.Lock()


def _fallos_recientes(correo: str, ahora: float) -> list[float]:
    recientes = [t for t in _fallos.get(correo, []) if ahora - t < VENTANA_SEGUNDOS]
    if recientes:
        _fallos[correo] = recientes
    else:
        _fallos.pop(correo, None)
    return recientes


def reiniciar_intentos() -> None:
    with _candado:
        _fallos.clear()


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, session: SessionDep) -> TokenResponse:
    correo = str(payload.correo).strip().lower()
    ahora = time.monotonic()
    with _candado:
        recientes = _fallos_recientes(correo, ahora)
        if len(recientes) >= MAX_INTENTOS:
            minutos = max(1, round((VENTANA_SEGUNDOS - (ahora - recientes[0])) / 60))
            raise HTTPException(
                status_code=429,
                detail=f"Demasiados intentos fallidos. Espera {minutos} min antes de volver a intentarlo.",
            )
    usuario = session.exec(select(Usuario).where(Usuario.correo == correo)).first()
    if usuario is None or not verify_password(payload.contrasena, usuario.contrasena_hash):
        with _candado:
            _fallos.setdefault(correo, []).append(ahora)
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos")
    with _candado:
        _fallos.pop(correo, None)
    if not usuario.activo:
        raise HTTPException(status_code=403, detail="Tu cuenta está desactivada; contacta al administrador")
    return TokenResponse(access_token=create_access_token(usuario.id))


@router.get("/me", response_model=UsuarioPublic)
def me(usuario: CurrentUser) -> Usuario:
    return usuario
