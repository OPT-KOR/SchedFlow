"""Plantillas de respuesta deterministas. El LLM NUNCA redacta lo que se le dice al usuario:
así no puede inventar confirmaciones, horarios ni precios."""
from __future__ import annotations

from datetime import date

from .timeutil import fmt_date, fmt_hhmm

ERRORES = {
    "servicio_ambiguo": "Encontré varios servicios que encajan; dime cuál exactamente.",
    "servicio_desconocido": "No reconocí ese servicio.",
    "fecha_pasada": "Esa fecha ya pasó.",
    "fecha_lejana": "Esa fecha queda demasiado lejos para agendar.",
    "fecha_rango": "Necesito un día concreto, no un periodo.",
    "fecha_formato": "No pude leer la fecha.",
    "fecha_inexistente": "Esa fecha no existe en el calendario.",
    "fecha_no_entendida": "No entendí la fecha.",
    "hora_formato": "No pude leer la hora.",
    "hora_no_entendida": "No entendí la hora.",
    "nombre_invalido": "Ese nombre no parece válido (sólo letras, de 2 a 60 caracteres).",
    "nombre_no_entendido": "No entendí el nombre.",
    "correo_invalido": "Ese correo no parece válido (ejemplo: ana@correo.com).",
    "telefono_invalido": "Ese teléfono no es válido (10 dígitos).",
    "identificador_invalido": "Necesito tu correo o tu teléfono (10 dígitos) para encontrar tus citas.",
    "cita_no_entendida": "No supe cuál cita elegiste; responde con el número.",
    "titulo_invalido": "No entendí qué anotar.",
    "titulo_sin_contenido": "No entendí qué anotar.",
    "titulo_no_entendido": "¿Cuál es el título de la tarea?",
    "no_entendi_dato": "No entendí ese dato.",
    "tarea_no_encontrada": "No encontré esa tarea.",
    "cambio_no_entendido": "No entendí qué cambiarle.",
    "motivo_invalido": "No entendí de qué es.",
}

_PREPS = ("con ", "de ", "del ", "para ", "sobre ", "al ", "a ", "en ")


def etiqueta_cita(servicio: str, notas: str | None) -> str:
    """«Cita» + «con el dentista» → «Cita con el dentista»; «Reunión» + «proyecto X» → «Reunión: proyecto X»."""
    if not notas:
        return servicio
    return f"{servicio} {notas}" if notas.lower().startswith(_PREPS) else f"{servicio}: {notas}"

PREGUNTAS = {
    "servicio": lambda c: "¿Qué quieres agendar? " + c["lista_servicios"],
    "fecha": lambda c: "¿Para qué día? (por ejemplo: mañana, el viernes, 20 de noviembre)",
    "hora": lambda c: c.get("sugerencia_hora") or "¿A qué hora? (por ejemplo: 5 pm, 10:30)",
    "nombre": lambda c: "¿A nombre de quién agendo?",
    "correo": lambda c: "¿Cuál es tu correo para enviarte la confirmación?",
    "telefono": lambda c: "¿Cuál es tu teléfono de contacto (10 dígitos)?",
    "identificador": lambda c: "Para encontrar tus citas dime tu correo o tu teléfono (el que usaste al agendar).",
    "cita_id": lambda c: c["lista_citas"],
    "titulo": lambda c: "¿Cuál es la tarea? Dime qué anoto (por ejemplo: comprar guantes, llamar al proveedor).",
    "motivo": lambda c: f"¿De qué es {c.get('el_servicio', 'la cita')}? (por ejemplo: entrevista de trabajo, revisar el "
                        f"proyecto con Luis; o di «nada más» si no quieres ponerle nombre)",
    "objetivo": lambda c: "¿Qué despejo? (por ejemplo: «despeja mañana», «despeja mis tareas»)",
    "cambio": lambda c: "¿Qué le cambio? Dime la nueva fecha («para el viernes»), el nuevo nombre («que diga comprar "
                        "leche») o «sin fecha».",
    "tarea_ids": lambda c: c["lista_tareas"] + "\n¿Cuál borro? Dime el número (o «todas»).",
}


def lista_servicios(servicios: list[dict]) -> str:
    return "Puedo apartar: " + "; ".join(
        f"{i}) {s['nombre']} ({s['duracion_min']} min" + (f", ${s['precio']:.0f}" if s.get("precio") else "") + ")"
        for i, s in enumerate(servicios, 1)) + "."


def lista_citas(citas: list[dict], con_recurso: bool = True) -> str:
    return "Encontré estas citas:\n" + "\n".join(
        f"{i}) {c['servicio']}" + (f" con {c['recurso']}" if con_recurso else "") + f" — {c['cuando']}"
        for i, c in enumerate(citas, 1)) + \
        "\n¿Cuál? Responde con el número."


def horarios(slots: list[dict], con_recurso: bool = True) -> str:
    return ", ".join(f"{fmt_hhmm(s['hora'])}" + (f" ({s['recurso']})" if s.get("recurso") and con_recurso else "")
                     for s in slots)


def alternativas(slots: list[dict], con_recurso: bool = True) -> str:
    return "\n".join(f"{i}) {fmt_date(date.fromisoformat(s['fecha']))}, {fmt_hhmm(s['hora'])}"
                     + (f" con {s['recurso']}" if con_recurso else "") for i, s in enumerate(slots, 1))


AYUDA = ("Puedo ayudarte a: agendar una cita, reprogramarla, cancelarla, ver tu agenda y tu disponibilidad, "
         "apuntarte en lista de espera; guardar, listar, completar o borrar tareas; decirte la hora, y cambiar mi voz "
         "o mi velocidad («habla más despacio»). Si me equivoco en un dato, dime «corrige el correo» (o el nombre, la "
         "hora…). Comandos: /tarea título @fecha · /tareas · "
         "/estado id estado · /citas · /reset · /ayuda.")
