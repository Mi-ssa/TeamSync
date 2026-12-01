"""Reglas de validación de lo que los usuarios pueden escribir.

Se usan como tipos en los esquemas (Annotated + AfterValidator) para que todos los
endpoints apliquen las mismas reglas: texto sin espacios de relleno ni caracteres de
control, longitudes máximas, contraseñas razonables y enlaces solo http(s).
"""

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from urllib.parse import urlparse

from pydantic import AfterValidator, BeforeValidator, Field

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LETRA = re.compile(r"[^\W\d_]")


def _limpiar(valor: str, multilinea: bool) -> str:
    valor = unicodedata.normalize("NFC", valor)
    valor = _CONTROL.sub("", valor)
    if multilinea:
        lineas = [re.sub(r"[ \t]+", " ", linea).strip() for linea in valor.replace("\r\n", "\n").split("\n")]
        valor = re.sub(r"\n{3,}", "\n\n", "\n".join(lineas))
    else:
        valor = re.sub(r"\s+", " ", valor)
    return valor.strip()


def texto(maximo: int, minimo: int = 1, multilinea: bool = False, requiere_letra: bool = False):
    """Texto obligatorio: se limpia y no puede quedar vacío."""

    def validar(valor: str) -> str:
        valor = _limpiar(valor, multilinea)
        if len(valor) < minimo:
            raise ValueError("no puede estar vacío" if minimo == 1 else f"debe tener al menos {minimo} caracteres")
        if len(valor) > maximo:
            raise ValueError(f"no puede tener más de {maximo} caracteres")
        if requiere_letra and not _LETRA.search(valor):
            raise ValueError("debe contener letras")
        return valor

    return AfterValidator(validar)


def texto_opcional(maximo: int, multilinea: bool = True):
    """Texto opcional: si queda vacío después de limpiarlo se guarda como nulo."""

    def validar(valor: str | None) -> str | None:
        if valor is None:
            return None
        valor = _limpiar(valor, multilinea)
        if not valor:
            return None
        if len(valor) > maximo:
            raise ValueError(f"no puede tener más de {maximo} caracteres")
        return valor

    return AfterValidator(validar)


def _validar_contrasena(valor: str) -> str:
    if len(valor) < 8:
        raise ValueError("debe tener al menos 8 caracteres")
    if len(valor) > 128:
        raise ValueError("no puede tener más de 128 caracteres")
    if not valor.strip():
        raise ValueError("no puede ser solo espacios")
    if not _LETRA.search(valor) or all(c.isalpha() for c in valor):
        raise ValueError("debe combinar letras con al menos un número o símbolo")
    if len(set(valor)) < 4:
        raise ValueError("es demasiado fácil de adivinar")
    return valor


def _validar_url(valor: str | None) -> str | None:
    if valor is None:
        return None
    valor = valor.strip()
    if not valor:
        return None
    if len(valor) > 500:
        raise ValueError("no puede tener más de 500 caracteres")
    partes = urlparse(valor)
    if partes.scheme not in ("http", "https") or not partes.netloc or " " in valor:
        raise ValueError("debe ser un enlace que empiece con http:// o https://")
    return valor


def _correo(valor: str) -> str:
    return valor.strip().lower() if isinstance(valor, str) else valor


def _validar_fecha_limite(valor: date | None) -> date | None:
    if valor is None:
        return None
    hoy = datetime.now(timezone.utc).date()
    # Un día de margen por la diferencia de zona horaria entre el navegador y el servidor.
    if valor < hoy - timedelta(days=1):
        raise ValueError("no puede ser una fecha pasada")
    if valor > hoy + timedelta(days=730):
        raise ValueError("no puede ser más de dos años después de hoy")
    return valor


Correo = Annotated[
    str,
    BeforeValidator(_correo),
    Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]
Contrasena = Annotated[str, AfterValidator(_validar_contrasena)]
ContrasenaLogin = Annotated[str, Field(min_length=1, max_length=128)]
UrlEvidencia = Annotated[str | None, AfterValidator(_validar_url)]
# Puntos: positivos, finitos y con un tope razonable; se redondean a 2 decimales.
Puntos = Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False), AfterValidator(lambda v: round(v, 2))]
FechaLimite = Annotated[date | None, AfterValidator(_validar_fecha_limite)]
