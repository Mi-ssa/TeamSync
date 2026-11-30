"""Mejoras pedidas en la revisión: duplicados, sugerencias de correo, avisos de invitación,
propuesta oculta al votar y fecha límite de entrega con recordatorios."""

from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlmodel import Session

import app.database as database
from app.models import Actividad
from test_iteracion1 import client, login, register, test_engine  # noqa: F401 (fixtures)
from test_iteracion2 import equipo, votar_todos


def nueva(client, proyecto_id, headers, responsable_id, **extra):
    datos = {"nombre": "Prototipo", "puntos_acordados": 3, "responsable_id": responsable_id}
    datos.update(extra)
    return client.post(f"/proyectos/{proyecto_id}/actividades", json=datos, headers=headers)


def titulos(client, headers) -> list[str]:
    return [n["titulo"] for n in client.get("/notificaciones", headers=headers).json()["notificaciones"]]


def test_no_se_duplican_actividades_en_la_fase(client: TestClient):
    proyecto_id, usuarios, headers = equipo(client, "Lider", "Ana")
    assert nueva(client, proyecto_id, headers[0], usuarios[1]["id"]).status_code == 201
    repetida = nueva(client, proyecto_id, headers[0], usuarios[1]["id"], nombre="  prototipo ")
    assert repetida.status_code == 409 and "Ya existe una actividad" in repetida.json()["detail"]
    assert nueva(client, proyecto_id, headers[0], usuarios[1]["id"], nombre="Prototipo final").status_code == 201


def test_sugerencias_de_correo_al_invitar(client: TestClient):
    proyecto_id, _, headers = equipo(client, "Lider", "Ana")
    register(client, "Beto Ruiz", "beto@example.com")
    register(client, "Berenice", "bere@escuela.mx")
    url = f"/proyectos/{proyecto_id}/candidatos"

    assert client.get(url, params={"q": "be"}, headers=headers[0]).json() == []  # muy corto
    correos = [c["correo"] for c in client.get(url, params={"q": "ber"}, headers=headers[0]).json()]
    assert correos == ["bere@escuela.mx"]
    por_nombre = client.get(url, params={"q": "ruiz"}, headers=headers[0]).json()
    assert [c["nombre"] for c in por_nombre] == ["Beto Ruiz"]
    # Quien ya está en el equipo (o el propio líder) no aparece.
    assert client.get(url, params={"q": "example"}, headers=headers[0]).json() == [
        {"id": por_nombre[0]["id"], "nombre": "Beto Ruiz", "correo": "beto@example.com"}
    ]
    # Solo el líder puede buscar.
    assert client.get(url, params={"q": "beto"}, headers=headers[1]).status_code == 403


def test_el_lider_se_entera_si_aceptan_o_rechazan(client: TestClient):
    proyecto_id, _, headers = equipo(client, "Lider", "Ana")
    assert "Ana aceptó tu invitación a «Proyecto»" in titulos(client, headers[0])
    register(client, "Beto", "beto@example.com")
    beto = login(client, "beto@example.com")
    inv = client.post(f"/proyectos/{proyecto_id}/invitaciones", json={"correo": "beto@example.com"}, headers=headers[0])
    client.post(f"/invitaciones/{inv.json()['id']}/responder", json={"respuesta": "rechazar"}, headers=beto)
    assert "Beto rechazó tu invitación a «Proyecto»" in titulos(client, headers[0])


def test_el_lider_decide_si_comparte_su_propuesta(client: TestClient):
    proyecto_id, usuarios, headers = equipo(client, "Lider", "Ana", "Beto")
    oculta = nueva(client, proyecto_id, headers[0], usuarios[1]["id"], puntos_acordados=8, propuesta_visible=False)
    assert oculta.status_code == 201
    act = oculta.json()["id"]
    listar = lambda h: next(a for a in client.get(f"/proyectos/{proyecto_id}/actividades", headers=h).json() if a["id"] == act)  # noqa: E731
    assert listar(headers[0])["puntos_acordados"] == 8  # el líder sí ve su propuesta
    assert listar(headers[1])["puntos_acordados"] is None and listar(headers[1])["propuesta_visible"] is False
    assert any("sin ver su propuesta" in n["mensaje"] for n in client.get("/notificaciones", headers=headers[1]).json()["notificaciones"])
    votar_todos(client, act, headers, 4)
    acordada = listar(headers[1])
    assert acordada["estado"] == "pendiente" and acordada["puntos_acordados"] == 4  # mediana de 8, 4, 4

    visible = nueva(client, proyecto_id, headers[0], usuarios[1]["id"], nombre="Pruebas", puntos_acordados=5)
    assert next(a for a in client.get(f"/proyectos/{proyecto_id}/actividades", headers=headers[1]).json()
                if a["id"] == visible.json()["id"])["puntos_acordados"] == 5


def test_fecha_limite_y_recordatorios(client: TestClient, test_engine):
    proyecto_id, usuarios, headers = equipo(client, "Lider", "Ana")
    hoy = datetime.now(timezone.utc).date()
    pasada = nueva(client, proyecto_id, headers[0], usuarios[1]["id"], fecha_limite=(hoy - timedelta(days=5)).isoformat())
    assert pasada.status_code == 422 and "fecha límite" in pasada.json()["detail"]
    lejana = nueva(client, proyecto_id, headers[0], usuarios[1]["id"], fecha_limite=(hoy + timedelta(days=900)).isoformat())
    assert lejana.status_code == 422

    manana = nueva(client, proyecto_id, headers[0], usuarios[1]["id"], fecha_limite=(hoy + timedelta(days=1)).isoformat())
    assert manana.status_code == 201 and manana.json()["fecha_limite"] == (hoy + timedelta(days=1)).isoformat()
    act = manana.json()["id"]
    votar_todos(client, act, headers, 3)
    assert "La entrega de «Prototipo» vence mañana" in titulos(client, headers[1])

    # Si la fecha ya pasó y no hay avance, se avisa al responsable y al líder.
    with Session(test_engine) as session:
        actividad = session.get(Actividad, act)
        actividad.fecha_limite = hoy - timedelta(days=2)
        session.add(actividad)
        session.commit()
    assert "Se venció la entrega de «Prototipo»" in titulos(client, headers[1])
    assert "1 entrega vencida en «Proyecto»" in titulos(client, headers[0])

    # Con el avance enviado ya no se recuerda.
    client.post(f"/actividades/{act}/avances", json={"descripcion": "Listo"}, headers=headers[1])
    with Session(test_engine) as session:
        actividad = session.get(Actividad, act)
        actividad.fecha_limite = hoy
        session.add(actividad)
        session.commit()
    assert "La entrega de «Prototipo» vence hoy" not in titulos(client, headers[1])


def test_bases_anteriores_reciben_las_columnas_nuevas(tmp_path, monkeypatch):
    viejo = create_engine(f"sqlite:///{tmp_path / 'vieja.db'}")
    with viejo.begin() as conexion:
        conexion.execute(text(
            "CREATE TABLE actividad (id INTEGER PRIMARY KEY, proyecto_id INTEGER, responsable_id INTEGER, "
            "nombre VARCHAR, descripcion VARCHAR, puntos_acordados FLOAT, fase INTEGER, estado VARCHAR, creado_en DATETIME)"
        ))
        conexion.execute(text("INSERT INTO actividad (id, nombre) VALUES (1, 'Vieja')"))
    monkeypatch.setattr(database, "engine", viejo)
    database.asegurar_columnas()
    columnas = {c["name"] for c in inspect(viejo).get_columns("actividad")}
    assert {"fecha_limite", "propuesta_visible"} <= columnas
    with viejo.connect() as conexion:
        assert conexion.execute(text("SELECT propuesta_visible FROM actividad")).scalar() == 1
    database.asegurar_columnas()  # se puede ejecutar de nuevo sin error
