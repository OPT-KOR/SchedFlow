"""Vocabularios del dominio (ya normalizados: minúsculas, sin acentos).

Las listas de patrones alimentan el AFN→AFD de `KeywordMatcher`. Se pueden ampliar
sin tocar el código de los autómatas (p. ej. desde el perfil del negocio).
"""
from __future__ import annotations

INTENT_PATTERNS: dict[str, list[str]] = {
    "AGENDAR": [
        "agendar", "agendame", "agendarme", "agenda una", "agenda me", "agendarla",
        "reservar", "reservame", "reserva", "reserva una", "reserva me", "apartar", "apartame",
        "programar", "programame", "sacar cita", "sacar una cita", "pedir cita",
        "pedir una cita", "hacer una cita", "hacer cita", "quiero cita", "quiero una cita",
        "necesito cita", "necesito una cita", "me gustaria una cita", "cita para",
        "nueva cita", "una cita",
    ],
    "AGENDAR_DEBIL": ["cita", "turno", "reservacion", "apartado", "quiero reservar"],
    "REPROGRAMAR": [
        "reprogramar", "reprograma", "reprogramame", "reagendar", "reagenda", "reagendame",
        "cambiar cita", "cambiar la cita", "cambiar mi cita", "cambia mi cita", "cambia la cita",
        "cambiar la hora", "cambiar el dia", "cambiar la fecha", "cambiar fecha", "cambiar mi hora",
        "cambiar el horario", "mover cita", "mover mi cita", "mover la cita", "mueve mi cita",
        "mueve la cita", "posponer", "pospon", "aplazar", "adelantar", "cambio de cita",
        "pasar mi cita", "pasar la cita",
    ],
    "CANCELAR": [
        "cancelar", "cancela", "cancelame", "cancelacion", "anular", "anula", "ya no voy",
        "ya no puedo ir", "ya no quiero la cita", "borrar cita", "borra mi cita", "eliminar cita",
        "elimina mi cita", "dar de baja", "borra la cita", "borra esa cita", "borra las citas", "borrar la cita",
        "elimina la cita", "elimina esa cita", "eliminar la cita", "quita la cita", "quita esa cita", "quitar la cita",
        "cancela la cita", "cancela esa cita", "cancela las citas", "cancela la del", "borra la del",
    ],
    "CONSULTAR_CITAS": [
        "mis citas", "que citas tengo", "mi proxima cita", "cuando es mi cita", "ver mis citas",
        "tengo citas", "tengo cita", "agenda de hoy", "mi agenda", "que tengo agendado",
        "citas agendadas", "citas pendientes", "proximas citas", "cuando tengo cita",
        "que citas", "cuales citas", "es mi cita", "que tengo", "tengo algo", "que hay para", "agenda del",
        "agenda para", "agenda de manana", "en el calendario", "en mi calendario", "en la agenda", "en mi agenda",
        "en agenda", "que hay en", "hay algo el", "hay algo para", "hay algo en", "alguna cita", "algo agendado",
        "mi dia", "como esta mi", "que hay pal", "que hay pa", "como ando", "de tiempo", "mi semana", "mi calendario",
        "revisa mi", "que tengo pal", "como tengo la", "como tengo mi", "como viene",
        "que tengo en", "citas de hoy", "citas de manana", "citas del", "citas para", "citas tengo", "citas hay", "a que hora me toca", "cuando me toca",
    ],
    "CONSULTAR_DISP": [
        "disponibilidad", "disponible", "disponibles", "horarios libres", "hay espacio",
        "hay lugar", "que horarios", "tienen horario", "cuando pueden", "hay cita", "huecos",
        "espacios libres", "horas libres", "estan libres", "horarios disponibles", "hay horario",
        "que horas hay", "tienen lugar", "esta libre", "estoy libre", "tengo libre", "tengo tiempo", "estoy disponible",
        "tengo espacio", "tengo hueco", "como estoy de tiempo", "como tengo la agenda", "me queda libre", "queda libre",
        "tengo chance", "hay chance",
    ],
    "TAREA": [
        "tarea", "tareas", "pendiente", "pendientes", "recuerdame", "apuntame", "anotame",
        "anota", "apunta", "por hacer", "agrega una tarea", "nueva tarea", "no se me olvide", "que no se me olvide",
        "no se me pase", "recordatorio", "anotalo", "apuntalo", "anotala", "apuntala",
    ],
    "LISTA_ESPERA": [
        "lista de espera", "avisame si", "avisame cuando", "avisenme", "me avisan si",
        "se libera", "si se desocupa", "en espera",
    ],
    "COMPLETAR_TAREA": [
        "como hecha", "como hecho", "como completada", "como terminada", "como lista", "ya termine la",
        "ya la termine", "ya la hice", "ya hice la tarea", "completa la tarea", "completar la tarea",
        "termine la tarea", "tarea hecha", "tarea completada", "tarea terminada", "marca la tarea",
        "ya esta hecha", "ya quedo", "ya lo hice", "ya la acabe", "ya lo acabe",
    ],
    "CORREGIR": [
        "me equivoque", "me confundi", "corrige", "corrigelo", "corrigela", "corregir", "correccion",
        "esta mal", "estan mal", "salio mal", "quedo mal", "reescribe", "reescribelo", "reescribir",
        "escribiste mal", "lo escribiste mal", "cambia el correo", "cambia mi correo", "cambiar el correo",
        "cambiar mi correo", "cambia el nombre", "cambia mi nombre", "cambiar el nombre", "otro correo",
        "el correo es otro", "ese no es mi correo", "ese no es mi nombre", "no es mi correo", "no es mi nombre",
    ],
    "INFO_SERVICIOS": [
        "que servicios", "servicios tienen", "servicios ofrecen", "servicios hay", "que ofrecen", "que hacen",
        "cuanto cuesta", "cuanto cuestan", "cuanto sale", "cuanto salen", "cuanto cobran", "cuanto cobras",
        "en cuanto sale", "precio", "precios", "costo", "costos", "tarifa", "tarifas", "lista de precios",
        "cuanto dura", "cuanto tarda",
    ],
    "INFO_HORARIO": [
        "a que hora abren", "a que hora cierran", "a que hora abre", "a que hora cierra", "horario de atencion",
        "horarios de atencion", "que dias abren", "que dias trabajan", "que dias atienden", "dias de atencion",
        "estan abiertos", "esta abierto", "abren hoy", "abren manana", "abren los", "abren el", "cierran el",
        "hasta que hora", "desde que hora", "cual es su horario", "cual es el horario",
    ],
    "INFO_NEGOCIO": [
        "donde estan", "donde se ubican", "donde queda", "donde se encuentran", "direccion", "ubicacion",
        "como llego", "como llegar", "aceptan", "tarjeta", "formas de pago", "forma de pago", "metodos de pago",
        "como puedo pagar", "puedo pagar", "transferencia", "efectivo", "estacionamiento",
        "su telefono", "telefono del negocio", "numero del negocio", "numero de ustedes",
    ],
    "HORA_FECHA": [
        "que hora es", "que horas son", "que dia es hoy", "que dia es", "que fecha es", "a cuanto estamos",
        "fecha de hoy",
    ],
    "REPETIR": [
        "repite", "repitelo", "repetir", "repiteme", "que dijiste", "no te escuche", "no escuche",
        "no te entendi", "dilo otra vez", "otra vez por favor", "como dijiste", "mande",
    ],
    "QUIEN_ERES": [
        "quien eres", "como te llamas", "cual es tu nombre", "que eres", "eres un robot", "eres humano",
        "eres una persona", "presentate",
    ],
    "CAMBIAR_VOZ": [
        "cambia de voz", "cambia tu voz", "cambia la voz", "cambiar de voz", "cambiar la voz", "cambiar tu voz",
        "otra voz", "probemos otra voz", "prueba otra voz", "pon otra voz", "usa otra voz", "voz diferente",
        "siguiente voz", "no me gusta tu voz", "no me gusta esa voz", "no me gusta esta voz",
        "no me gusta como te escuchas", "no me gusta como te oyes", "no me gusta como suenas", "voz anterior",
        "la voz de antes", "regresa a la voz", "vuelve a la voz", "usa la voz", "pon la voz", "ponte la voz",
        "cambia a la voz", "voz original", "suenas muy", "suenas raro", "suenas feo", "suenas robot", "cambiate la voz",
        "cambiate de voz", "usa una voz", "pon una voz", "voz de mujer", "voz de hombre", "voz femenina", "voz masculina",
        "tu voz no me gusta", "otra vocecita",
    ],
    "VELOCIDAD_VOZ": [
        "habla mas rapido", "hablas muy lento", "hablas lento", "mas rapido", "mas rapidito", "mas aprisa",
        "acelera", "acelerale", "apurale", "habla mas lento", "hablas muy rapido", "hablas rapido", "mas lento",
        "mas despacio", "habla despacio", "mas pausado", "mas calmado", "baja la velocidad", "sube la velocidad",
        "velocidad normal", "habla normal", "a velocidad normal", "vas muy rapido", "vas muy lento", "vas rapido",
        "vas lento", "bajale a la velocidad", "bajale tantito", "subele a la velocidad", "bajale", "subele",
        "muy acelerado", "habla mas tranquilo",
    ],
    "GRACIAS": ["gracias", "muchas gracias", "te agradezco", "mil gracias", "muy amable"],
    "DESPEDIDA": ["adios", "hasta luego", "nos vemos", "eso es todo", "es todo", "bye", "chao", "hasta pronto",
                  "hasta manana"],
    "SALUDO": ["hola", "buenas", "buenos dias", "buenas tardes", "buenas noches", "que tal", "hey", "saludos",
               "que onda", "quiubo", "que hubo", "que hay de nuevo"],
    "AYUDA": ["ayuda", "ayudame", "que puedes hacer", "como funciona", "que haces", "menu", "opciones",
              "para que sirves", "que sabes hacer", "en que me ayudas", "que se puede hacer"],
    "AFIRMAR": [
        "si", "sip", "claro", "correcto", "confirmo", "confirma", "confirmado", "ok", "okay",
        "dale", "va", "vale", "esta bien", "de acuerdo", "perfecto", "adelante", "exacto",
        "afirmativo", "listo", "asi es", "por favor confirma", "si por favor",
    ],
    "NEGAR": [
        "no", "nel", "nop", "mejor no", "negativo", "para nada", "no gracias", "dejalo",
        "olvidalo", "no quiero", "no es correcto", "incorrecto",
    ],
    "URGENTE": [
        "urgente", "urgencia", "lo antes posible", "cuanto antes", "hoy mismo", "ya mismo",
        "de inmediato", "inmediatamente", "emergencia", "es urgente", "asap", "lo mas pronto",
    ],
}

WEEKDAYS: dict[str, int] = {
    "lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4,
    "sabado": 5, "sabados": 5, "domingo": 6, "domingos": 6,
}
WEEKDAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

MONTHS: dict[str, int] = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}
MONTH_NAMES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre",
]

NUMBER_WORDS: dict[str, int] = {
    "un": 1, "uno": 1, "una": 1, "primero": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
    "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12,
    "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
    "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuno": 21, "veintidos": 22,
    "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26,
    "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30,
}

PARTE_DIA_RANGOS = {"manana": ("08:00", "12:00"), "tarde": ("12:00", "18:00"), "noche": ("18:00", "22:00")}
