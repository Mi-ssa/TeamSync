# Plan de pruebas de TeamSync

Este documento detalla las pruebas que se realizan a TeamSync: las automáticas del servidor y del cliente, los recorridos completos en el navegador y las pruebas con usuarios que quedan planeadas.

## 1. Objetivo y alcance

Comprobar que TeamSync cumple los requisitos del modelado AMENITIES:

- La distribución de tareas es acordada por el equipo (votación por mediana).
- El aporte de cada integrante es visible y lo validan sus pares.
- La retroalimentación llega a cada integrante, es anónima y es útil.
- La declaración de contribución refleja lo que cada quien aportó.

Además, se comprueba que la aplicación es segura, accesible (WCAG 2.1 AA) y fácil de usar.

| Nivel | Qué prueba | Herramienta | Cuándo se ejecuta |
|---|---|---|---|
| Unitarias e integración (servidor) | Reglas de negocio y API | pytest + TestClient de FastAPI | En cada cambio, antes de subirlo |
| Unitarias (cliente) | Componentes y cálculos de Angular | Jasmine + Karma (Chrome sin ventana) | En cada cambio del cliente |
| De extremo a extremo (E2E) | Flujos completos con varios usuarios | Playwright con Chrome | Antes de cada entrega |
| Usabilidad y piloto | Que los usuarios finales logren sus tareas | Sesiones moderadas y cuestionario SUS | Trabajo futuro (sección 6) |

## 2. Cómo ejecutarlas

```bash
# Servidor (38 pruebas)
cd server
python -m pytest -q

# Cliente
cd client
npx ng test --watch=false --browsers=ChromeHeadless
npx ng build --configuration development   # además verifica las plantillas
```

Las pruebas del servidor usan una base SQLite temporal, así que no tocan `teamsync.db`.

## 3. Pruebas automáticas del servidor (38)

| Archivo | Casos | Qué se verifica |
|---|---|---|
| `test_iteracion1.py` | 5 | Registro, inicio de sesión y perfil. Solo quien acepta la invitación entra al proyecto. Flujo actividad → avance → aprobación. Rechazar un avance exige un comentario. |
| `test_iteracion2.py` | 4 | Los puntos se acuerdan por votación (mediana) y el líder puede cerrarla con mayoría. Nadie aprueba su propio avance. Parte justa, revisión entre pares, cierre de fase y firma de la declaración. Quien no aportó no firma. Funciones del administrador. |
| `test_notificaciones.py` | 5 | Avisos de invitación, votos, avances y rechazos (con su comentario). Los recordatorios salen una vez al día. Cada quien lee solo sus avisos. |
| `test_retroalimentacion.py` | 3 | La retroalimentación se entrega anónima al cerrar la fase. Cada quien ve solo la suya. En equipos de dos se avisa que no es anónima. Los comentarios demasiado largos se rechazan. |
| `test_agradecimientos.py` | 5 | Un «gracias» genérico no basta y uno concreto sí. Solo se agradecen avances aprobados. Los agradecimientos no suman a la contribución y la colección es privada. |
| `test_seguridad.py` | 5 | Datos basura se rechazan con mensajes en español. Se limitan los intentos de contraseña. Se validan los textos de proyectos y actividades. Las invitaciones respetan el estado de la cuenta y el límite de integrantes. Hay controles de fase y de proyecto concluido. |
| `test_mejoras.py` | 6 | No se duplican actividades en la misma fase (sin importar mayúsculas ni espacios). Se sugieren correos al invitar. El líder se entera si aceptan o rechazan su invitación. El líder decide si comparte su propuesta de puntos. Fecha límite con recordatorios. Las bases anteriores reciben las columnas nuevas. |

### Casos detallados de las mejoras más recientes

| ID | Caso | Pasos | Resultado esperado |
|---|---|---|---|
| M-01 | Actividad duplicada | Crear «Maqueta» y después «  maqueta » en la misma fase | La segunda responde 409 «Ya existe una actividad…». En otra fase sí se permite. |
| M-02 | Sugerencias de correo | El líder escribe 3 o más letras de un correo o nombre | Aparecen hasta 6 cuentas activas que aún no están en el equipo ni tienen invitación pendiente. Con menos de 3 letras no hay lista. Si no es líder, recibe 403. |
| M-03 | Aviso al aceptar o rechazar | Una persona invitada responde la invitación | El líder recibe «X aceptó…» o «X rechazó tu invitación a «P»». |
| M-04 | Propuesta oculta | El líder crea la actividad sin mostrar su propuesta | Durante la votación, los demás reciben `puntos_acordados = null` y el líder sí ve su número. Al cerrar la votación se muestra la mediana. |
| M-05 | Fecha límite | Crear una actividad con fecha límite; avanzar el reloj a 2 días antes, al día y a después de la fecha | La persona responsable recibe un aviso en cada momento (sin repetirlo el mismo día). Al vencer, el líder recibe «N entrega(s) vencida(s)». Si ya hay un avance pendiente, no se avisa. No se aceptan fechas pasadas ni a más de 2 años. |
| M-06 | Migración | Abrir una base creada con la versión anterior | Se agregan `fecha_limite` y `propuesta_visible` sin perder datos. |

## 4. Pruebas automáticas del cliente

- `app.spec.ts`: la aplicación arranca.
- `project-detail.component.spec.ts`: el avance del proyecto se calcula solo con los puntos aprobados, y las actividades en votación no cuentan.
- `ng build` compila todas las plantillas en modo estricto, así que detecta errores de tipos y de enlaces.

## 5. Recorridos de extremo a extremo (Playwright)

Cada recorrido levanta el servidor con una base vacía y abre una sesión de navegador separada por usuario (líder Ana, integrantes Beto y Caro). En cada pantalla se registran los errores de JavaScript y se miden los contrastes de color (deben ser 0 textos bajo AA).

| Recorrido | Pasos principales | Criterio de aceptación |
|---|---|---|
| Flujo completo | Registro → crear proyecto → invitar → aceptar → crear actividades → votar → registrar avance → revisión entre pares → cerrar fase → firmar declaración | Termina sin errores. La declaración muestra los puntos validados de cada integrante. |
| Votación y revisión | Tres actividades: votan los tres y el líder cierra con mayoría. Un integrante aprueba el avance de otro y el líder no puede aprobar el suyo. | Los estados cambian a «En curso» y luego a «Aprobada». El avance del proyecto se actualiza. |
| Retroalimentación y agradecimientos | Revisión entre pares con comentarios, cierre de fase y agradecimiento concreto | Cada quien ve su retroalimentación sin nombres. El agradecimiento genérico se rechaza. |
| Notificaciones | Invitación, voto, avance, rechazo y recordatorios | La campana muestra el contador y cada aviso lleva a su pantalla. |
| Seguridad | Datos inválidos en formularios e intentos repetidos de contraseña | Mensajes claros en español y bloqueo temporal. |
| Mejoras | Un solo botón para crear la primera actividad. Punto de ayuda abierto con teclado y con clic. Actividad con fecha límite «Entrega hoy» y propuesta oculta. Nombre duplicado. Sugerencias de correo al escribir «dan». Una cuenta no registrada muestra «Pídele que se registre». Sin la palabra «check-in» en la interfaz. | Todos los mensajes aparecen y no hay errores en la página. |

## 6. Pruebas planeadas con usuarios finales (trabajo futuro)

### 6.1 Pruebas de usabilidad

- **Participantes:** de 5 a 8 estudiantes universitarios que trabajen en equipo y 2 docentes. Como segunda ronda, un grupo de nivel medio superior.
- **Procedimiento:** sesiones moderadas de 30 minutos. Se usa el protocolo de pensar en voz alta y un proyecto de ejemplo ya cargado.
- **Tareas:**
  1. Crear un proyecto e invitar a dos compañeros usando la lista de sugerencias.
  2. Definir una actividad con fecha límite y decidir si mostrar su propuesta de puntos.
  3. Votar los puntos de una actividad.
  4. Registrar un avance con evidencia.
  5. Revisar y rechazar el avance de un compañero con un comentario útil.
  6. Hacer la revisión entre pares de la fase.
  7. Encontrar su retroalimentación y su parte justa.
  8. Firmar la declaración de contribución.
- **Métricas:**
  - Tasa de éxito por tarea.
  - Tiempo por tarea.
  - Número de errores.
  - Uso de los puntos de ayuda.
  - Puntaje SUS (System Usability Scale).
- **Criterios de aceptación:**
  - Al menos 80 % de éxito en cada tarea.
  - SUS promedio de 68 o más.
  - Ningún problema que impida terminar una tarea.

### 6.2 Piloto en un curso

- **Duración:** un proyecto real de 3 a 4 semanas con al menos 3 equipos.
- **Medición antes y después:**
  - Percepción de equidad en la distribución del trabajo.
  - Motivación (escala breve basada en Malone).
  - Utilidad de la retroalimentación.
  - Percepción de holgazanería social y de free riding.
- **Datos de uso:**
  - Avances registrados antes de la fecha límite.
  - Revisiones entre pares completadas.
  - Comentarios de retroalimentación que describen acciones concretas.
- **Criterio de éxito:** mejora en la percepción de equidad y al menos 90 % de revisiones entre pares completadas.

## 7. Registro de defectos

Cada defecto se registra como *issue* en GitHub con:

- Pasos para reproducirlo.
- Resultado esperado y resultado obtenido.
- Captura de pantalla.
- Severidad (bloqueante, mayor o menor).

Una corrección se acepta cuando incluye una prueba automática que reproduce el caso y todas las pruebas pasan.
