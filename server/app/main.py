from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.database import create_db_and_tables
from app.routers import actividades, admin, auth, fases, notificaciones, proyectos


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    create_db_and_tables()
    yield


app = FastAPI(title="TeamSync API", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Nombres que ve el usuario para cada campo cuando algo no es válido.
_CAMPOS = {
    "nombre": "El nombre",
    "correo": "El correo",
    "contrasena": "La contraseña",
    "descripcion": "La descripción",
    "puntos_acordados": "Los puntos",
    "puntos": "Los puntos",
    "responsable_id": "El responsable",
    "url_evidencia": "El enlace de evidencia",
    "comentario": "El comentario",
    "mensaje": "El mensaje",
    "fortaleza": "Lo que hizo bien",
    "mejora": "Lo que puede mejorar",
    "comunicacion": "La calificación de comunicación",
    "calidad": "La calificación de calidad",
    "compromiso": "La calificación de compromiso",
    "evaluado_id": "La persona evaluada",
    "estado": "La decisión",
    "respuesta": "La respuesta",
    "porcentaje_minimo": "El porcentaje mínimo",
    "dias_inactividad": "Los días de inactividad",
    "fase": "La fase",
    "fecha_limite": "La fecha límite",
    "propuesta_visible": "La opción de mostrar la propuesta",
    "q": "La búsqueda",
}


def _mensaje_error(error: dict) -> str:
    campo = next((str(x) for x in reversed(error.get("loc", ())) if isinstance(x, str) and x != "body"), "")
    etiqueta = _CAMPOS.get(campo, "Un dato")
    tipo = error.get("type", "")
    ctx = error.get("ctx") or {}
    if tipo == "value_error":
        return f"{etiqueta} {str(ctx.get('error', error.get('msg', '')))}."
    mensajes = {
        "missing": "es obligatorio",
        "string_too_long": f"no puede tener más de {ctx.get('max_length')} caracteres",
        "string_too_short": f"debe tener al menos {ctx.get('min_length')} caracteres",
        "string_pattern_mismatch": "no tiene un formato válido",
        "greater_than": f"debe ser mayor que {ctx.get('gt')}",
        "greater_than_equal": f"debe ser al menos {ctx.get('ge')}",
        "less_than": f"debe ser menor que {ctx.get('lt')}",
        "less_than_equal": f"no puede ser mayor que {ctx.get('le')}",
        "finite_number": "debe ser un número válido",
        "float_parsing": "debe ser un número",
        "int_parsing": "debe ser un número entero",
        "int_from_float": "debe ser un número entero",
        "bool_parsing": "debe ser sí o no",
        "literal_error": "no es un valor permitido",
        "string_type": "debe ser texto",
        "date_from_datetime_parsing": "debe ser una fecha válida",
        "date_parsing": "debe ser una fecha válida",
        "date_type": "debe ser una fecha válida",
    }
    if tipo == "json_invalid":
        return "La solicitud no tiene un formato válido."
    return f"{etiqueta} {mensajes.get(tipo, 'no es válido')}."


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Devuelve el primer problema como texto en español, que es lo que muestra el cliente."""
    errores = exc.errors()
    detalle = _mensaje_error(errores[0]) if errores else "La solicitud no es válida."
    return JSONResponse(status_code=422, content={"detail": detalle, "errores": len(errores)})


app.include_router(auth.router)
app.include_router(proyectos.router)
app.include_router(actividades.router)
app.include_router(fases.router)
app.include_router(admin.router)
app.include_router(notificaciones.router)


@app.get("/health", tags=["Sistema"])
def health() -> dict[str, str]:
    return {"status": "ok"}
