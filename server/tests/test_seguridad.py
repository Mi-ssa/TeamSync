"""Límites de lo que un usuario puede escribir o hacer."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models import Proyecto, Usuario
from app.routers.auth import MAX_INTENTOS, reiniciar_intentos
from app.routers.proyectos import MAX_INTEGRANTES
from test_iteracion1 import client, login, register, test_engine  # noqa: F401 (fixtures)
from test_iteracion2 import actividad, equipo, votar_todos


@pytest.fixture(autouse=True)
def _sin_bloqueos():
    reiniciar_intentos()
    yield
    reiniciar_intentos()


def registro(client, **cambios):
    datos = {"nombre": "Ana López", "correo": "ana@example.com", "contrasena": "clave-segura1"}
    datos.update(cambios)
    return client.post("/auth/register", json=datos)


def test_registro_rechaza_datos_basura_con_mensaje_en_espanol(client: TestClient):
    casos = [
        ({"nombre": "    "}, "El nombre"),
        ({"nombre": "12345"}, "debe contener letras"),
        ({"correo": "no-es-correo"}, "El correo"),
        ({"contrasena": "12345678"}, "letras"),
        ({"contrasena": "soloLetras"}, "número o símbolo"),
        ({"contrasena": "aaaaaaa1"}, "fácil de adivinar"),
        ({"contrasena": "corta1"}, "al menos 8"),
        ({"contrasena": "x1" * 70}, "128"),
    ]
    for cambios, esperado in casos:
        respuesta = registro(client, **cambios)
        assert respuesta.status_code == 422, cambios
        detalle = respuesta.json()["detail"]
        assert isinstance(detalle, str) and esperado in detalle, (cambios, detalle)

    # Espacios de más y mayúsculas en el correo se normalizan.
    creado = registro(client, nombre="  Ana   López ", correo="  ANA@Example.com ")
    assert creado.status_code == 201
    assert creado.json()["nombre"] == "Ana López" and creado.json()["correo"] == "ana@example.com"
    assert registro(client, correo="ana@EXAMPLE.com").status_code == 409


def test_login_frena_a_quien_adivina_contrasenas(client: TestClient):
    register(client, "Ana", "ana@example.com")
    # Una contraseña enorme no se procesa (evita gastar CPU en el hash).
    enorme = client.post("/auth/login", json={"correo": "ana@example.com", "contrasena": "a" * 10_000})
    assert enorme.status_code == 422

    for _ in range(MAX_INTENTOS):
        malo = client.post("/auth/login", json={"correo": "ana@example.com", "contrasena": "equivocada"})
        assert malo.status_code == 401
    bloqueado = client.post("/auth/login", json={"correo": "ana@example.com", "contrasena": "contrasena-segura"})
    assert bloqueado.status_code == 429 and "Demasiados intentos" in bloqueado.json()["detail"]

    reiniciar_intentos()
    assert client.post(
        "/auth/login", json={"correo": "ana@example.com", "contrasena": "contrasena-segura"}
    ).status_code == 200


def test_proyectos_y_actividades_validan_lo_que_se_escribe(client: TestClient):
    proyecto_id, usuarios, headers = equipo(client, "Lider", "Ana")
    assert client.post("/proyectos", json={"nombre": "   "}, headers=headers[0]).status_code == 422
    larga = client.post("/proyectos", json={"nombre": "P", "descripcion": "x" * 2001}, headers=headers[0])
    assert larga.status_code == 422 and "2000" in larga.json()["detail"]

    url = f"/proyectos/{proyecto_id}/actividades"
    base = {"nombre": "Tarea", "puntos_acordados": 3, "responsable_id": usuarios[1]["id"]}
    for cambios in ({"puntos_acordados": 0}, {"puntos_acordados": -2}, {"puntos_acordados": 10_000},
                    {"nombre": "   "}, {"descripcion": "y" * 1001}, {"responsable_id": 0}):
        respuesta = client.post(url, json={**base, **cambios}, headers=headers[0])
        assert respuesta.status_code == 422, cambios
    # Un integrante no crea actividades ni puede asignar a alguien ajeno al proyecto.
    assert client.post(url, json=base, headers=headers[1]).status_code == 403
    ajeno = register(client, "Ajeno", "ajeno@example.com")
    assert client.post(url, json={**base, "responsable_id": ajeno["id"]}, headers=headers[0]).status_code == 400

    act = actividad(client, proyecto_id, headers[0], usuarios[1]["id"], 3)
    assert client.post(f"/actividades/{act}/votos", json={"puntos": 0}, headers=headers[1]).status_code == 422
    votar_todos(client, act, headers, 3)

    avances = f"/actividades/{act}/avances"
    for cuerpo in ({"descripcion": "   "}, {"descripcion": "Listo", "url_evidencia": "javascript:alert(1)"},
                   {"descripcion": "Listo", "url_evidencia": "ftp://archivo"}):
        assert client.post(avances, json=cuerpo, headers=headers[1]).status_code == 422, cuerpo
    ok = client.post(avances, json={"descripcion": "  Listo  ", "url_evidencia": " "}, headers=headers[1])
    assert ok.status_code == 201 and ok.json()["descripcion"] == "Listo" and ok.json()["url_evidencia"] is None


def test_invitaciones_respetan_estado_de_cuenta_y_limite(client: TestClient, test_engine):
    proyecto_id, _, headers = equipo(client, "Lider")
    url = f"/proyectos/{proyecto_id}/invitaciones"

    inactivo = register(client, "Inactivo", "inactivo@example.com")
    with Session(test_engine) as session:
        usuario = session.get(Usuario, inactivo["id"])
        usuario.activo = False
        session.add(usuario)
        session.commit()
    assert client.post(url, json={"correo": "inactivo@example.com"}, headers=headers[0]).status_code == 409

    # Quien rechazó puede volver a ser invitado.
    ana = register(client, "Ana", "ana@example.com")
    ana_headers = login(client, "ana@example.com")
    inv = client.post(url, json={"correo": "ana@example.com"}, headers=headers[0]).json()
    client.post(f"/invitaciones/{inv['id']}/responder", json={"respuesta": "rechazar"}, headers=ana_headers)
    otra = client.post(url, json={"correo": "ana@example.com"}, headers=headers[0])
    assert otra.status_code == 201 and otra.json()["estado"] == "pendiente"
    assert otra.json()["usuario_id"] == ana["id"]

    # Tope de integrantes (líder + invitaciones pendientes).
    for i in range(MAX_INTEGRANTES - 2):
        register(client, f"Persona {i}", f"p{i}@example.com")
        assert client.post(url, json={"correo": f"p{i}@example.com"}, headers=headers[0]).status_code == 201
    register(client, "Sobra", "sobra@example.com")
    lleno = client.post(url, json={"correo": "sobra@example.com"}, headers=headers[0])
    assert lleno.status_code == 409 and "máximo" in lleno.json()["detail"]


def test_fase_fuera_de_rango_y_proyecto_concluido(client: TestClient, test_engine):
    proyecto_id, usuarios, headers = equipo(client, "Lider", "Ana")
    assert client.get(f"/proyectos/{proyecto_id}/contribucion?fase=99", headers=headers[0]).status_code == 400
    assert client.get(f"/proyectos/{proyecto_id}/contribucion?fase=0", headers=headers[0]).status_code == 400

    en_votacion = actividad(client, proyecto_id, headers[0], usuarios[1]["id"], 2)
    register(client, "Tarde", "tarde@example.com")
    tarde_headers = login(client, "tarde@example.com")
    invitacion = client.post(
        f"/proyectos/{proyecto_id}/invitaciones", json={"correo": "tarde@example.com"}, headers=headers[0]
    ).json()
    with Session(test_engine) as session:
        proyecto = session.get(Proyecto, proyecto_id)
        proyecto.estado = "concluido"
        session.add(proyecto)
        session.commit()

    # Con el proyecto concluido ya no se vota, no se invita ni se acepta una invitación.
    assert client.post(f"/actividades/{en_votacion}/votos", json={"puntos": 2}, headers=headers[1]).status_code == 409
    assert client.post(f"/actividades/{en_votacion}/cerrar-votacion", headers=headers[0]).status_code == 409
    register(client, "Otra", "otra@example.com")
    assert client.post(
        f"/proyectos/{proyecto_id}/invitaciones", json={"correo": "otra@example.com"}, headers=headers[0]
    ).status_code == 409
    aceptar = client.post(
        f"/invitaciones/{invitacion['id']}/responder", json={"respuesta": "aceptar"}, headers=tarde_headers
    )
    assert aceptar.status_code == 409
