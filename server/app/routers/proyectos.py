from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from sqlmodel import func, select

from app.auth import CurrentUser, SessionDep
from app.models import Actividad, Participacion, Proyecto, Usuario, VotoPuntos
from app.notificaciones import enlace_proyecto, ids_miembros, notificar, notificar_varios
from app.reglas import actividad_public, exigir_proyecto_activo, miembros_aceptados
from app.schemas import (
    CandidatoInvitacion,
    ActividadCreate,
    ActividadPublic,
    IntegrantePublic,
    InvitacionCreate,
    InvitacionDecision,
    InvitacionResponse,
    ProyectoCreate,
    ProyectoListResponse,
    ProyectoPublic,
)


router = APIRouter(tags=["Proyectos e invitaciones"])


def normalizar_nombre(nombre: str) -> str:
    return " ".join(nombre.split()).casefold()


def texto_fecha(fecha) -> str:
    return f"; entrega a más tardar el {fecha.strftime('%d/%m/%Y')}" if fecha else ""

# Tamaño máximo de un equipo (incluye al líder y las invitaciones pendientes).
MAX_INTEGRANTES = 10


def get_accepted_participation(session: SessionDep, proyecto_id: int, usuario_id: int) -> Participacion:
    participacion = session.exec(
        select(Participacion).where(
            Participacion.proyecto_id == proyecto_id,
            Participacion.usuario_id == usuario_id,
            Participacion.estado == "aceptada",
        )
    ).first()
    if participacion is None:
        raise HTTPException(status_code=403, detail="No tienes acceso a este proyecto")
    return participacion


@router.post("/proyectos", response_model=ProyectoPublic, status_code=status.HTTP_201_CREATED)
def crear_proyecto(payload: ProyectoCreate, usuario: CurrentUser, session: SessionDep) -> ProyectoPublic:
    proyecto = Proyecto(
        nombre=payload.nombre,
        descripcion=payload.descripcion,
        creado_por_id=usuario.id,
    )
    session.add(proyecto)
    session.flush()
    session.add(
        Participacion(
            proyecto_id=proyecto.id,
            usuario_id=usuario.id,
            rol="lider",
            estado="aceptada",
            respondido_en=datetime.now(timezone.utc),
        )
    )
    session.commit()
    session.refresh(proyecto)
    return ProyectoPublic.from_model(proyecto)


@router.get("/proyectos", response_model=ProyectoListResponse)
def listar_proyectos(usuario: CurrentUser, session: SessionDep) -> ProyectoListResponse:
    participaciones = session.exec(
        select(Participacion).where(Participacion.usuario_id == usuario.id)
    ).all()
    proyectos: list[ProyectoPublic] = []
    invitaciones: list[InvitacionResponse] = []
    for participacion in participaciones:
        proyecto = session.get(Proyecto, participacion.proyecto_id)
        if proyecto is None:
            continue
        if participacion.estado == "aceptada":
            proyectos.append(ProyectoPublic.from_model(proyecto))
        elif participacion.estado == "pendiente":
            invitaciones.append(InvitacionResponse.from_model(participacion, proyecto.nombre))
    return ProyectoListResponse(proyectos=proyectos, invitaciones_pendientes=invitaciones)


@router.post(
    "/proyectos/{proyecto_id}/invitaciones",
    response_model=InvitacionResponse,
    status_code=status.HTTP_201_CREATED,
)
def invitar_integrante(
    proyecto_id: int, payload: InvitacionCreate, usuario: CurrentUser, session: SessionDep
) -> InvitacionResponse:
    proyecto = session.get(Proyecto, proyecto_id)
    if proyecto is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    lider = get_accepted_participation(session, proyecto_id, usuario.id)
    if lider.rol != "lider":
        raise HTTPException(status_code=403, detail="Solo el líder puede invitar integrantes")
    exigir_proyecto_activo(proyecto)

    correo = str(payload.correo).strip().lower()
    invitado = session.exec(select(Usuario).where(Usuario.correo == correo)).first()
    if invitado is None:
        raise HTTPException(status_code=404, detail="No existe un usuario registrado con ese correo")
    if invitado.id == usuario.id:
        raise HTTPException(status_code=409, detail="No puedes invitarte a tu propio proyecto")
    if not invitado.activo:
        raise HTTPException(status_code=409, detail="Esa cuenta está desactivada; no se puede invitar")
    participaciones = session.exec(select(Participacion).where(Participacion.proyecto_id == proyecto_id)).all()
    existente = next((p for p in participaciones if p.usuario_id == invitado.id), None)
    if existente is not None and existente.estado != "rechazada":
        raise HTTPException(status_code=409, detail="El usuario ya tiene una invitación o participación")
    ocupados = sum(1 for p in participaciones if p.estado in ("aceptada", "pendiente"))
    if ocupados >= MAX_INTEGRANTES:
        raise HTTPException(
            status_code=409, detail=f"El equipo ya tiene el máximo de {MAX_INTEGRANTES} integrantes e invitaciones"
        )

    if existente is not None:
        # Quien rechazó antes puede volver a recibir una invitación.
        participacion = existente
        participacion.estado = "pendiente"
        participacion.respondido_en = None
        participacion.creado_en = datetime.now(timezone.utc)
    else:
        participacion = Participacion(proyecto_id=proyecto_id, usuario_id=invitado.id)
    session.add(participacion)
    notificar(
        session,
        invitado.id,
        "invitacion",
        f"Te invitaron a «{proyecto.nombre}»",
        f"{usuario.nombre} te invitó a colaborar. Acepta o rechaza la invitación en tu tablero.",
        "/dashboard",
    )
    session.commit()
    session.refresh(participacion)
    return InvitacionResponse.from_model(participacion, proyecto.nombre)


@router.post("/invitaciones/{invitacion_id}/responder", response_model=InvitacionResponse)
def responder_invitacion(
    invitacion_id: int, payload: InvitacionDecision, usuario: CurrentUser, session: SessionDep
) -> InvitacionResponse:
    participacion = session.get(Participacion, invitacion_id)
    if participacion is None or participacion.usuario_id != usuario.id:
        raise HTTPException(status_code=404, detail="Invitación no encontrada")
    if participacion.estado != "pendiente":
        raise HTTPException(status_code=409, detail="La invitación ya fue respondida")
    proyecto = session.get(Proyecto, participacion.proyecto_id)
    if proyecto is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    if payload.respuesta == "aceptar" and proyecto.estado != "activo":
        raise HTTPException(status_code=409, detail="El proyecto ya concluyó; no puedes unirte")
    participacion.estado = "aceptada" if payload.respuesta == "aceptar" else "rechazada"
    participacion.respondido_en = datetime.now(timezone.utc)
    session.add(participacion)
    if participacion.estado == "aceptada":
        notificar(
            session,
            proyecto.creado_por_id,
            "equipo",
            f"{usuario.nombre} aceptó tu invitación a «{proyecto.nombre}»",
            "Ya forma parte del equipo; puedes asignarle actividades.",
            enlace_proyecto(proyecto.id, "integrantes"),
        )
    else:
        notificar(
            session,
            proyecto.creado_por_id,
            "equipo",
            f"{usuario.nombre} rechazó tu invitación a «{proyecto.nombre}»",
            "Si fue un error, puedes volver a invitarle desde Integrantes.",
            enlace_proyecto(proyecto.id, "integrantes"),
        )
    session.commit()
    session.refresh(participacion)
    return InvitacionResponse.from_model(participacion, proyecto.nombre)


@router.get("/proyectos/{proyecto_id}", response_model=ProyectoPublic)
def obtener_proyecto(proyecto_id: int, usuario: CurrentUser, session: SessionDep) -> ProyectoPublic:
    proyecto = session.get(Proyecto, proyecto_id)
    if proyecto is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    get_accepted_participation(session, proyecto_id, usuario.id)
    return ProyectoPublic.from_model(proyecto)


@router.get("/proyectos/{proyecto_id}/integrantes", response_model=list[IntegrantePublic])
def listar_integrantes(proyecto_id: int, usuario: CurrentUser, session: SessionDep) -> list[IntegrantePublic]:
    if session.get(Proyecto, proyecto_id) is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    get_accepted_participation(session, proyecto_id, usuario.id)
    participaciones = session.exec(
        select(Participacion).where(
            Participacion.proyecto_id == proyecto_id,
            Participacion.estado == "aceptada",
        )
    ).all()
    integrantes: list[IntegrantePublic] = []
    for participacion in participaciones:
        integrante = session.get(Usuario, participacion.usuario_id)
        if integrante is not None:
            integrantes.append(
                IntegrantePublic(
                    id=integrante.id,
                    nombre=integrante.nombre,
                    correo=integrante.correo,
                    rol=participacion.rol,
                )
            )
    return integrantes


@router.get("/proyectos/{proyecto_id}/candidatos", response_model=list[CandidatoInvitacion])
def buscar_candidatos(
    proyecto_id: int, q: str, usuario: CurrentUser, session: SessionDep
) -> list[CandidatoInvitacion]:
    """Sugerencias mientras el líder escribe el correo: cuentas activas que aún no están en el equipo."""
    proyecto = session.get(Proyecto, proyecto_id)
    if proyecto is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    if get_accepted_participation(session, proyecto_id, usuario.id).rol != "lider":
        raise HTTPException(status_code=403, detail="Solo el líder puede invitar integrantes")
    texto = q.strip().lower()
    # Se exigen 3 caracteres para no listar cuentas con una sola letra.
    if len(texto) < 3 or len(texto) > 254:
        return []
    ocupados = {
        p.usuario_id
        for p in session.exec(select(Participacion).where(Participacion.proyecto_id == proyecto_id)).all()
        if p.estado in ("aceptada", "pendiente")
    }
    patron = f"%{texto.replace('%', '').replace('_', '')}%"
    usuarios = session.exec(
        select(Usuario)
        .where(Usuario.activo == True)  # noqa: E712 (comparación de SQL)
        .where(Usuario.correo.like(patron) | func.lower(Usuario.nombre).like(patron))
        .order_by(Usuario.correo)
        .limit(15)
    ).all()
    return [
        CandidatoInvitacion(id=u.id, nombre=u.nombre, correo=u.correo)
        for u in usuarios
        if u.id not in ocupados
    ][:6]


@router.post(
    "/proyectos/{proyecto_id}/actividades",
    response_model=ActividadPublic,
    status_code=status.HTTP_201_CREATED,
)
def crear_actividad(
    proyecto_id: int, payload: ActividadCreate, usuario: CurrentUser, session: SessionDep
) -> ActividadPublic:
    proyecto = session.get(Proyecto, proyecto_id)
    if proyecto is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    lider = get_accepted_participation(session, proyecto_id, usuario.id)
    if lider.rol != "lider":
        raise HTTPException(status_code=403, detail="Solo el líder puede crear actividades")
    exigir_proyecto_activo(proyecto)
    responsable = session.exec(
        select(Participacion).where(
            Participacion.proyecto_id == proyecto_id,
            Participacion.usuario_id == payload.responsable_id,
            Participacion.estado == "aceptada",
        )
    ).first()
    if responsable is None:
        raise HTTPException(status_code=400, detail="El responsable debe ser integrante aceptado del proyecto")
    # Evita actividades duplicadas en la misma fase (mismo nombre sin importar mayúsculas ni espacios).
    clave = normalizar_nombre(payload.nombre)
    existentes = session.exec(
        select(Actividad).where(Actividad.proyecto_id == proyecto_id, Actividad.fase == proyecto.fase_actual)
    ).all()
    if any(normalizar_nombre(a.nombre) == clave for a in existentes):
        raise HTTPException(
            status_code=409, detail=f"Ya existe una actividad llamada «{payload.nombre}» en esta fase"
        )

    actividad = Actividad(
        proyecto_id=proyecto_id,
        responsable_id=payload.responsable_id,
        nombre=payload.nombre.strip(),
        descripcion=payload.descripcion,
        puntos_acordados=payload.puntos_acordados,
        fase=proyecto.fase_actual,
        fecha_limite=payload.fecha_limite,
        propuesta_visible=payload.propuesta_visible,
    )
    # Historia 3: si hay más integrantes, los puntos del líder son solo una propuesta
    # (su voto) y el equipo vota antes de que la actividad se pueda trabajar.
    en_equipo = len(miembros_aceptados(session, proyecto_id)) > 1
    actividad.estado = "votacion" if en_equipo else "pendiente"
    session.add(actividad)
    session.flush()
    if en_equipo:
        session.add(VotoPuntos(actividad_id=actividad.id, usuario_id=usuario.id, puntos=payload.puntos_acordados))
        notificar_varios(
            session,
            ids_miembros(session, proyecto_id, excepto=usuario.id),
            "votacion",
            f"Vota los puntos de «{actividad.nombre}»",
            (
                f"{usuario.nombre} propuso {payload.puntos_acordados:g} puntos en «{proyecto.nombre}». Da tu voto."
                if payload.propuesta_visible
                else f"{usuario.nombre} definió una actividad en «{proyecto.nombre}». Da tu voto sin ver su propuesta."
            ),
            enlace_proyecto(proyecto_id, "actividades"),
        )
    elif actividad.responsable_id != usuario.id:
        notificar(
            session,
            actividad.responsable_id,
            "actividad",
            f"Te asignaron «{actividad.nombre}»",
            f"Vale {actividad.puntos_acordados:g} puntos en «{proyecto.nombre}»{texto_fecha(actividad.fecha_limite)}.",
            enlace_proyecto(proyecto_id, "actividades"),
        )
    session.commit()
    session.refresh(actividad)
    return actividad_public(session, actividad, usuario.id)


@router.get("/proyectos/{proyecto_id}/actividades", response_model=list[ActividadPublic])
def listar_actividades(proyecto_id: int, usuario: CurrentUser, session: SessionDep) -> list[ActividadPublic]:
    if session.get(Proyecto, proyecto_id) is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    get_accepted_participation(session, proyecto_id, usuario.id)
    actividades = session.exec(select(Actividad).where(Actividad.proyecto_id == proyecto_id)).all()
    return [actividad_public(session, actividad, usuario.id) for actividad in actividades]
