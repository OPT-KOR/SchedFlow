"""Banco de paráfrasis (conjunto de DESARROLLO): muchas formas de pedir lo mismo, coloquiales, con muletillas y con
errores típicos del reconocimiento de voz. Se evalúa de punta a punta (qué hace el agente), no sólo la intención.

A diferencia de `holdout.py` (conjunto honesto que no se toca), este banco SÍ se usa para encontrar y corregir fallos:
sustituye a «hablarle raro» al asistente durante horas.

Etiqueta = resultado esperado:
  flujo abierto  → agendar · cancelar · reprogramar · tarea · borrar_tarea · despejar · lista_espera
  respuesta      → AGENDA (le muestra lo que tiene) · TAREAS (lista tareas) · HECHA (marca tarea) · VOZ · VELOCIDAD
                   · HORA · INFO · SALUDO · AYUDA · GRACIAS · DESPEDIDA · QUIEN
"""
PARAFRASIS: list[tuple[str, str]] = [
    # ---------------------------------------------------------------- agendar
    ("agéndame una cita mañana a las 4", "agendar"),
    ("ponme una cita el viernes en la mañana", "agendar"),
    ("apúntame una reunión el lunes a las 10", "agendar"),
    ("quiero agendar algo para el jueves", "agendar"),
    ("hazme una cita pal martes", "agendar"),
    ("necesito una cita para la otra semana", "agendar"),
    ("méteme una llamada mañana a las 12", "agendar"),
    ("programa una junta el miércoles a las 5 de la tarde", "agendar"),
    ("resérvame un espacio el sábado", "agendar"),
    ("crea una cita para pasado mañana", "agendar"),
    ("oye jarvis agenda una reunión con el contador mañana", "agendar"),
    ("agrega al calendario una cita el viernes a las 3", "agendar"),
    ("anota en la agenda una reunión el lunes", "agendar"),
    ("ocupo una cita para mañana", "agendar"),
    ("me puedes agendar el dentista el jueves a las 11", "agendar"),
    ("agenda una cita", "agendar"),
    ("quisiera hacer una cita", "agendar"),
    ("aparta el lunes a las 9 para una reunión", "agendar"),
    ("ajenda una cita mañana a las 4", "agendar"),                  # voz: «ajenda»
    ("a genda una reunión el viernes", "agendar"),                  # voz: palabra partida
    ("agenta una cita para el jueves", "agendar"),
    ("agendame una sita el lunes", "agendar"),
    ("pon una videollamada el martes a las 6", "agendar"),
    ("necesito ver al doctor el viernes, agéndalo", "agendar"),
    ("bloquea el jueves a las 4 para una junta", "agendar"),
    ("guárdame un lugar el sábado en la mañana para una cita", "agendar"),
    ("quiero una reunión mañana temprano", "agendar"),
    ("agrega una cita en mi calendario el lunes a las 2", "agendar"),
    ("me agendas una llamada con mi jefe mañana", "agendar"),
    ("hay que agendar una reunión el viernes", "agendar"),

    # ---------------------------------------------------------------- consultar agenda / disponibilidad
    ("qué tengo mañana", "AGENDA"),
    ("qué tengo para hoy", "AGENDA"),
    ("qué hay en mi agenda", "AGENDA"),
    ("dime mi agenda de la semana", "AGENDA"),
    ("qué pendientes tengo el sábado", "AGENDA"),
    ("tengo algo el viernes", "AGENDA"),
    ("estoy libre el lunes", "AGENDA"),
    ("cómo está mi día mañana", "AGENDA"),
    ("qué citas tengo", "AGENDA"),
    ("cuándo es mi próxima cita", "AGENDA"),
    ("revisa mi calendario", "AGENDA"),
    ("léeme la agenda de mañana", "AGENDA"),
    ("qué onda con mi agenda", "AGENDA"),
    ("tengo tiempo el jueves en la tarde", "AGENDA"),
    ("qué hay pal sábado", "AGENDA"),
    ("qué tengo en el calendario el lunes", "AGENDA"),
    ("muéstrame mis citas", "AGENDA"),
    ("hay espacio mañana", "AGENDA"),
    ("qué disponibilidad tengo el viernes", "AGENDA"),
    ("qué tengo agendado", "AGENDA"),
    ("qué tengo en mi ajenda", "AGENDA"),                            # voz
    ("qué hay en el calendario para el salado", "AGENDA"),           # voz: «salado» = sábado
    ("cómo ando de tiempo esta semana", "AGENDA"),
    ("me queda libre el martes", "AGENDA"),
    ("a qué hora es mi cita de mañana", "AGENDA"),

    # ---------------------------------------------------------------- cancelar
    ("cancela mi cita de mañana", "cancelar"),
    ("borra la cita del sábado", "cancelar"),
    ("quita la reunión del sábado", "cancelar"),
    ("ya no voy a ir a la cita del sábado, cancélala", "cancelar"),
    ("elimina la llamada del sábado", "cancelar"),
    ("anula la cita de mañana", "cancelar"),
    ("bórrame la cita que tengo el sábado", "cancelar"),
    ("cancela lo del sábado", "cancelar"),
    ("ya no quiero la cita de mañana", "cancelar"),
    ("se canceló la reunión del sábado, quítala", "cancelar"),
    ("borra esa cita", "cancelar"),
    ("cancelar cita", "cancelar"),
    ("vorra la cita del sábado", "cancelar"),                        # voz
    ("cansela mi cita de mañana", "cancelar"),
    ("ya no tengo la reunión del sábado, sácala de la agenda", "cancelar"),

    # ---------------------------------------------------------------- reprogramar
    ("cambia mi cita de mañana para el viernes", "reprogramar"),
    ("mueve la cita del sábado al lunes", "reprogramar"),
    ("pasa la reunión del sábado a las 11", "reprogramar"),
    ("recorre mi cita de mañana una hora", "reprogramar"),
    ("reagenda la llamada del sábado para el martes", "reprogramar"),
    ("la cita de mañana mejor pásala al jueves", "reprogramar"),
    ("cámbiame la hora de la cita de mañana a las 6", "reprogramar"),
    ("necesito mover mi cita", "reprogramar"),
    ("adelanta la cita de mañana a las 10", "reprogramar"),
    ("pospón la reunión del sábado", "reprogramar"),
    ("cambia la cita del sábado", "reprogramar"),
    ("muebe la cita de mañana al viernes", "reprogramar"),           # voz

    # ---------------------------------------------------------------- crear tarea
    ("anota comprar leche", "tarea"),
    ("recuérdame pagar la luz el viernes", "tarea"),
    ("agrega una tarea: llamar al banco", "tarea"),
    ("apunta que tengo que llevar el carro al taller", "tarea"),
    ("nueva tarea revisar el proyecto", "tarea"),
    ("pon en mis pendientes mandar el reporte", "tarea"),
    ("no se me olvide comprar las tortillas", "tarea"),
    ("agrégame a pendientes recoger el paquete mañana", "tarea"),
    ("tengo que estudiar para el examen, anótalo", "tarea"),
    ("guarda una tarea de lavar el coche", "tarea"),
    ("recuérdame que hay que regar las plantas", "tarea"),
    ("anótame hablarle a mi mamá", "tarea"),
    ("agrega una tarea", "tarea"),
    ("crea una tarea para mañana", "tarea"),
    ("añade pagar el internet a mis pendientes", "tarea"),
    ("recuerdame comprar pan", "tarea"),
    ("a grega una tarea de comprar café", "tarea"),                  # voz
    ("hagrega una tarea limpiar el cuarto", "tarea"),                # voz
    ("apuntame ir al banco el lunes", "tarea"),
    ("ponme un recordatorio de tomar la pastilla", "tarea"),

    # ---------------------------------------------------------------- ver tareas
    ("mis tareas", "TAREAS"),
    ("qué tareas tengo", "TAREAS"),
    ("qué pendientes tengo", "TAREAS"),
    ("lístame mis tareas", "TAREAS"),
    ("enséñame los pendientes", "TAREAS"),
    ("qué me falta por hacer", "TAREAS"),
    ("léeme mis tareas", "TAREAS"),
    ("dime las tareas que tengo", "TAREAS"),
    ("cuáles son mis pendientes", "TAREAS"),
    ("lista de tareas", "TAREAS"),
    ("qué tengo pendiente por hacer", "TAREAS"),
    ("listame mas tareas", "TAREAS"),
    ("muestra todas las tareas", "TAREAS"),
    ("qué tareas hay", "TAREAS"),
    ("las tareas", "TAREAS"),

    # ---------------------------------------------------------------- borrar tareas
    ("borra la tarea 1", "borrar_tarea"),
    ("elimina la tarea de comprar pan", "borrar_tarea"),
    ("quita el pendiente de pagar la luz", "borrar_tarea"),
    ("borra todas las tareas", "borrar_tarea"),
    ("bórrame una tarea", "borrar_tarea"),
    ("ya no necesito la tarea del pan, bórrala", "borrar_tarea"),
    ("saca de mis pendientes lo de la luz", "borrar_tarea"),
    ("elimina una tarea", "borrar_tarea"),
    ("borra sataria", "borrar_tarea"),                               # voz: «borra tarea»
    ("borra la tarea número 2", "borrar_tarea"),
    ("quítame la tarea de pagar la luz", "borrar_tarea"),

    # ---------------------------------------------------------------- completar tarea
    ("ya compré el pan", "HECHA"),
    ("marca como hecha la tarea 1", "HECHA"),
    ("ya pagué la luz", "HECHA"),
    ("la tarea de comprar pan ya está", "HECHA"),
    ("terminé la tarea 2", "HECHA"),
    ("ya quedó lo del pan", "HECHA"),

    # ---------------------------------------------------------------- despejar
    ("despeja mi agenda", "despejar"),
    ("despeja mañana", "despejar"),
    ("limpia mi agenda del sábado", "despejar"),
    ("vacía mi calendario de mañana", "despejar"),
    ("libera mi día de mañana", "despejar"),
    ("cancela todas mis citas", "despejar"),
    ("borra todo lo de mañana", "despejar"),
    ("despeja mis tareas", "despejar"),
    ("despejame el sábado", "despejar"),
    ("quiero mi agenda limpia mañana, quita todo", "despejar"),
    ("borra todas las citas", "despejar"),
    ("despeja el día", "despejar"),

    # ---------------------------------------------------------------- lista de espera
    ("avísame si se libera un espacio el viernes", "lista_espera"),
    ("ponme en lista de espera para el lunes", "lista_espera"),

    # ---------------------------------------------------------------- voz
    ("no me gusta tu voz", "VOZ"),
    ("cambia de voz", "VOZ"),
    ("ponte otra voz", "VOZ"),
    ("suenas muy robot, cambia", "VOZ"),
    ("prueba con otra voz", "VOZ"),
    ("usa una voz de mujer", "VOZ"),
    ("cámbiate la voz", "VOZ"),
    ("habla más rápido", "VELOCIDAD"),
    ("habla más despacio", "VELOCIDAD"),
    ("hablas muy lento", "VELOCIDAD"),
    ("vas muy rápido", "VELOCIDAD"),
    ("más lento por favor", "VELOCIDAD"),
    ("acelérale tantito", "VELOCIDAD"),
    ("bájale a la velocidad", "VELOCIDAD"),
    ("habla normal", "VELOCIDAD"),

    # ---------------------------------------------------------------- hora, info, social
    ("qué hora es", "HORA"),
    ("qué día es hoy", "HORA"),
    ("a cuánto estamos", "HORA"),
    ("qué fecha es", "HORA"),
    ("que ora es", "HORA"),                                          # voz
    ("quebra es", "HORA"),                                           # voz: «qué hora es»
    ("qué servicios tienes", "INFO"),
    ("cuánto dura una reunión", "INFO"),
    ("a qué hora abren", "INFO"),
    ("hola", "SALUDO"),
    ("buenas tardes", "SALUDO"),
    ("qué onda jarvis", "SALUDO"),
    ("qué puedes hacer", "AYUDA"),
    ("ayúdame", "AYUDA"),
    ("para qué sirves", "AYUDA"),
    ("gracias", "GRACIAS"),
    ("muchas gracias jarvis", "GRACIAS"),
    ("te pasaste, gracias", "GRACIAS"),
    ("adiós", "DESPEDIDA"),
    ("eso es todo", "DESPEDIDA"),
    ("nos vemos", "DESPEDIDA"),
    ("quién eres", "QUIEN"),
    ("qué eres", "QUIEN"),
    ("cómo te llamas", "QUIEN"),
]


# ------------------------------------------------------------------ evaluación de punta a punta
FLOWS = {"agendar", "cancelar", "reprogramar", "tarea", "borrar_tarea", "despejar", "lista_espera", "consultar_disp"}
INTENT_TO_LABEL = {
    "CONSULTAR_CITAS": "AGENDA", "CONSULTAR_DISP": "AGENDA", "LISTAR_TAREAS": "TAREAS", "COMPLETAR_TAREA": "HECHA",
    "CAMBIAR_VOZ": "VOZ", "VELOCIDAD_VOZ": "VELOCIDAD", "HORA_FECHA": "HORA", "INFO_SERVICIOS": "INFO",
    "INFO_HORARIO": "INFO", "INFO_NEGOCIO": "INFO", "SALUDO": "SALUDO", "AYUDA": "AYUDA", "GRACIAS": "GRACIAS",
    "DESPEDIDA": "DESPEDIDA", "QUIEN_ERES": "QUIEN", "ABRIR": "ABRIR", "VER": "VER",
}


def outcome(r, st_ipend) -> str:
    """Qué hizo el agente con la frase, en la misma escala que las etiquetas."""
    t = r.text
    if r.flujo:
        return "AGENDA" if r.flujo == "consultar_disp" else r.flujo
    if t.startswith("✅ Listo: la tarea"):
        return "editar_tarea"
    if "lo tienes libre" in t:                           # contestó y además ofreció agendar ese día
        return "AGENDA"
    if st_ipend and st_ipend.get("flow"):                # «¿Quieres …? Responde sí o no»: confirmación de intención
        return "?" + st_ipend["flow"]
    if t.startswith(("✅ Tarea", "Sí. Dime, por ejemplo")):
        return "tarea"
    if t.startswith(("Tus tareas", "No tienes tareas")):
        return "TAREAS"
    if t.startswith("✅ Marqué"):
        return "HECHA"
    if "ya está despejado" in t:
        return "despejar"
    if t.startswith(("No tienes citas para", "No tienes citas próximas")):
        return "cancelar"
    if t.startswith(("No te entendí", "Sigo sin entender")):
        return "NO_ENTENDIDO"
    return INTENT_TO_LABEL.get(r.intent or "", r.intent or "?")


def seed_state(app) -> None:
    """Agenda de ejemplo: una cita mañana 5 pm, una el sábado 9 am y dos tareas (para que cancelar/borrar tengan qué)."""
    for frase, mot in (("agenda una cita mañana a las 5 de la tarde", "con el dentista"),
                       ("agenda una llamada el sábado a las 9 de la mañana", "con el banco")):
        for m in (frase, mot, "ana@gmail.com", "Ana López", "sí"):
            app.agent.handle("app-seed", m)
    app.agent.handle("app-seed", "/tarea comprar pan")
    app.agent.handle("app-seed", "/tarea pagar la luz @viernes")


def evaluate_agent(make_app, data=PARAFRASIS, progress=None) -> dict:
    """Cada frase en una app nueva (misma agenda de partida) y sesión de dueño. Devuelve exactitud y fallos."""
    ok = soft = 0
    fails, por_etiqueta = [], {}
    for i, (text, gold) in enumerate(data):
        app = make_app()
        seed_state(app)
        r = app.agent.handle(f"app-eval{i}", text)
        st = app.agent._load(f"app-eval{i}")
        got = outcome(r, st.get("ipend"))
        if (st.get("ipend") or {}).get("reformulada"):      # «¿Quisiste decir «…»?» → el usuario dice que sí
            r2 = app.agent.handle(f"app-eval{i}", "sí")
            got = "?" + outcome(r2, app.agent._load(f"app-eval{i}").get("ipend"))
        hit = got == gold
        half = got == "?" + gold                       # acertó, pero preguntó «¿quieres …?» antes
        ok += hit
        soft += half
        e = por_etiqueta.setdefault(gold, [0, 0])
        e[0] += hit or half
        e[1] += 1
        if not hit:
            fails.append({"frase": text, "esperado": gold, "obtuvo": got, "respuesta": r.text[:120],
                          "llm": r.trace.get("llm"), "reformulado": r.trace.get("reformulado")})
        if progress:
            progress(i, len(data))
    n = len(data)
    return {"n": n, "exactitud": round(ok / n, 3), "con_confirmacion": round((ok + soft) / n, 3),
            "por_etiqueta": {k: f"{a}/{b}" for k, (a, b) in sorted(por_etiqueta.items())}, "fallos": fails}


# ------------------------------------------------------------------ conjunto de PRUEBA (no se corrige contra él)
# Escrito después de las correcciones, con otras palabras. Mide si lo aprendido del banco de desarrollo generaliza.
PARAFRASIS_PRUEBA: list[tuple[str, str]] = [
    ("sácame una cita para el viernes", "agendar"), ("quiero ver al nutriólogo el lunes, agéndalo", "agendar"),
    ("organiza una reunión con el equipo el jueves a las 9", "agendar"), ("me urge una cita hoy", "agendar"),
    ("ponle una llamada a las 4 con el proveedor", "agendar"), ("acomódame una junta el martes", "agendar"),
    ("haz espacio en la agenda para una reunión mañana", "agendar"), ("agenda llamada con Luis el viernes", "agendar"),
    ("ajéndame una sita mañana", "agendar"), ("registra una cita el lunes a las 8", "agendar"),
    ("qué onda con mañana, tengo algo", "AGENDA"), ("dime qué tengo el viernes", "AGENDA"),
    ("cuántas citas tengo esta semana", "AGENDA"), ("tengo algo agendado el lunes", "AGENDA"),
    ("qué me toca hoy", "AGENDA"), ("enséñame la agenda", "AGENDA"), ("cómo viene el jueves", "AGENDA"),
    ("ando libre el domingo", "AGENDA"), ("qué hay para pasado mañana", "AGENDA"),
    ("quítame la cita de mañana", "cancelar"), ("ya no va la reunión del sábado", "cancelar"),
    ("cancélame la llamada del sábado", "cancelar"), ("bórrame la junta del sábado", "cancelar"),
    ("elimina mi cita", "cancelar"), ("descarta la cita de mañana", "cancelar"),
    ("muéveme la cita de mañana al lunes", "reprogramar"), ("cambia la reunión del sábado al domingo", "reprogramar"),
    ("la llamada del sábado pásala a las 12", "reprogramar"), ("atrasa una hora la cita de mañana", "reprogramar"),
    ("reprograma la cita del sábado", "reprogramar"),
    ("apunta que debo pagar la renta", "tarea"), ("recuérdame llamar a mi abuela el domingo", "tarea"),
    ("nueva tarea: comprar foco", "tarea"), ("que no se me pase enviar la factura", "tarea"),
    ("agrega a mis pendientes cortar el pasto", "tarea"), ("anótame comprar croquetas", "tarea"),
    ("pon de tarea revisar el correo", "tarea"), ("hay que lavar la ropa, apúntalo", "tarea"),
    ("qué tareas me faltan", "TAREAS"), ("qué pendientes hay", "TAREAS"), ("enséñame mis tareas", "TAREAS"),
    ("cuáles tareas tengo pendientes", "TAREAS"), ("dame la lista de pendientes", "TAREAS"),
    ("borra la tarea de pagar la luz", "borrar_tarea"), ("elimina el pendiente del pan", "borrar_tarea"),
    ("quita la tarea 2", "borrar_tarea"), ("borra mis tareas", "borrar_tarea"),
    ("ya terminé lo de la luz", "HECHA"), ("ya compré lo del pan", "HECHA"), ("marca la tarea del pan como lista", "HECHA"),
    ("despeja la agenda del sábado", "despejar"), ("limpia mi calendario", "despejar"),
    ("cancela todo lo de mañana", "despejar"), ("vacía mis pendientes", "despejar"),
    ("cámbiame de voz porfa", "VOZ"), ("esa voz no me late, otra", "VOZ"), ("prueba otra vocecita", "VOZ"),
    ("háblame más lento", "VELOCIDAD"), ("estás hablando muy rápido", "VELOCIDAD"), ("más rapidito", "VELOCIDAD"),
    ("me dices la hora", "HORA"), ("qué día es mañana", "HORA"),
    ("qué tipo de citas manejas", "INFO"), ("cuánto dura una llamada", "INFO"),
    ("buenos días jarvis", "SALUDO"), ("quiubo", "SALUDO"), ("cómo me puedes ayudar", "AYUDA"),
    ("gracias, muy amable", "GRACIAS"), ("ya es todo, bye", "DESPEDIDA"), ("tú quién eres", "QUIEN"),
]


# ------------------------------------------------------------------ generación 1: TAREAS (con énfasis en editarlas)
# Agenda de partida (seed_state): #1 «comprar pan» (sin fecha), #2 «pagar la luz» (vence el viernes).
PARAFRASIS_TAREAS: list[tuple[str, str]] = [
    # editar: mover de día / renombrar / quitar fecha
    ("mueve la tarea de pagar la luz para el lunes", "editar_tarea"),
    ("la tarea 2 pásala al sábado", "editar_tarea"),
    ("cambia la fecha de la tarea 1 a mañana", "editar_tarea"),
    ("la tarea del pan es para el domingo", "editar_tarea"),
    ("recorre la tarea de la luz al lunes", "editar_tarea"),
    ("pospón la tarea 2", "editar_tarea"),
    ("posterga la tarea de pagar la luz", "editar_tarea"),
    ("edita la tarea 1", "editar_tarea"),
    ("quiero editar una tarea", "editar_tarea"),
    ("modifica la tarea del pan", "editar_tarea"),
    ("puedes cambiar una tarea", "editar_tarea"),
    ("renombra la tarea 1 a comprar pan integral", "editar_tarea"),
    ("cámbiale el nombre a la tarea 2 por pagar la luz y el gas", "editar_tarea"),
    ("a la tarea 2 quítale la fecha", "editar_tarea"),
    ("la tarea 1 ahora es para el jueves", "editar_tarea"),
    ("la tarea de comprar pan va para el martes", "editar_tarea"),
    ("adelanta la tarea de la luz para mañana", "editar_tarea"),
    ("atrasa la tarea 2 al domingo", "editar_tarea"),
    ("cambia la tarea 1", "editar_tarea"),
    ("mueve el pendiente de pagar la luz al lunes", "editar_tarea"),
    ("muebe la tarea 2 al lunes", "editar_tarea"),                    # voz
    ("cambia la tarea de pagar la luz para el próximo lunes", "editar_tarea"),
    ("corrige la tarea 1", "editar_tarea"),
    ("reprograma la tarea de la luz", "editar_tarea"),
    # crear (frases que se parecen a editar o listar)
    ("agrega una tarea para el viernes de pagar el agua", "tarea"),
    ("pon una tarea de revisar el correo", "tarea"),
    ("nueva tarea para el lunes: mandar la factura", "tarea"),
    ("anota cambiar el aceite del carro", "tarea"),
    ("recuérdame mover el carro mañana", "tarea"),
    ("apunta pasar por la tintorería", "tarea"),
    ("agrégame la tarea de estudiar autómatas", "tarea"),
    ("tengo que pagar la tarjeta, anótalo", "tarea"),
    ("que no se me olvide llamar al dentista", "tarea"),
    ("hay que comprar croquetas, apúntalo", "tarea"),
    ("pendiente nuevo: imprimir la tesis", "tarea"),
    # listar
    ("qué tareas tengo para el viernes", "TAREAS"),
    ("cuáles son mis tareas", "TAREAS"),
    ("lee mis pendientes", "TAREAS"),
    ("qué tengo por hacer", "TAREAS"),
    ("muéstrame las tareas", "TAREAS"),
    ("qué tareas me quedan", "TAREAS"),
    ("tengo tareas pendientes", "TAREAS"),
    # borrar
    ("borra la tarea del pan", "borrar_tarea"),
    ("elimina el pendiente 2", "borrar_tarea"),
    ("quita la tarea de pagar la luz", "borrar_tarea"),
    ("bórrame todas las tareas", "borrar_tarea"),
    ("ya no quiero la tarea del pan, quítala", "borrar_tarea"),
    ("elimina mis pendientes", "borrar_tarea"),
    # completar
    ("ya hice la tarea 1", "HECHA"),
    ("marca la del pan como hecha", "HECHA"),
    ("ya terminé de pagar la luz", "HECHA"),
    ("la tarea 2 ya quedó", "HECHA"),
    ("ya compré el pan, márcala", "HECHA"),
    ("completa la tarea de la luz", "HECHA"),
]

# ------------------------------------------------------------------ generación 2: GENERAL (todas las funciones)
PARAFRASIS_GENERAL: list[tuple[str, str]] = [
    # computadora: abrir / buscar / música
    ("abre youtube", "ABRIR"), ("ábreme el google", "ABRIR"), ("me abres gmail", "ABRIR"),
    ("puedes abrir notion", "ABRIR"), ("abre whatsapp", "ABRIR"), ("abre la calculadora", "ABRIR"),
    ("abre el bloc de notas", "ABRIR"), ("abre mis archivos", "ABRIR"), ("abre la configuración", "ABRIR"),
    ("entra a facebook", "ABRIR"), ("ve a youtube", "ABRIR"), ("abre el explorador", "ABRIR"),
    ("abre una pestaña de google", "ABRIR"), ("abre spotify", "ABRIR"), ("inicia la calculadora", "ABRIR"),
    ("busca recetas de chilaquiles en google", "ABRIR"), ("busca videos de gatos en youtube", "ABRIR"),
    ("búscame el clima de irapuato en internet", "ABRIR"), ("pon bad bunny en spotify", "ABRIR"),
    ("ponme música de peso pluma", "ABRIR"), ("reproduce lofi para estudiar", "ABRIR"),
    ("quiero escuchar a luis miguel", "ABRIR"), ("toca algo de queen en youtube", "ABRIR"),
    ("pon música", "ABRIR"), ("abre yutub", "ABRIR"),                   # voz
    # cámara
    ("qué ves", "VER"), ("me ves", "VER"), ("ya me ves", "VER"), ("qué tengo en la mano", "VER"),
    ("mira esto", "VER"), ("qué es esto que te muestro", "VER"), ("puedes ver lo que tengo", "VER"),
    ("describe lo que ves", "VER"), ("qué estás viendo", "VER"), ("usa la cámara y dime qué hay", "VER"),
    ("reconoces esto", "VER"),
    # agendar (con y sin motivo)
    ("agenda una cita con el doctor mañana a las 9", "agendar"), ("ponme una reunión con mi equipo el lunes", "agendar"),
    ("necesito una llamada con el banco el viernes", "agendar"), ("hazme un espacio para una junta el jueves", "agendar"),
    ("agenda una videollamada el martes a las 4", "agendar"), ("quiero apartar una cita", "agendar"),
    ("agéndame una reunión mañana", "agendar"), ("me agendas al dentista el lunes", "agendar"),
    # agenda / disponibilidad
    ("qué tengo hoy", "AGENDA"), ("tengo algo mañana", "AGENDA"), ("qué hay en mi calendario el viernes", "AGENDA"),
    ("cómo tengo la semana", "AGENDA"), ("estoy libre el jueves", "AGENDA"), ("qué citas hay el sábado", "AGENDA"),
    # cancelar / mover / despejar
    ("cancela la cita con el dentista", "cancelar"), ("quita la llamada del sábado", "cancelar"),
    ("mueve la cita de mañana al jueves", "reprogramar"), ("cambia la llamada del sábado a las 12", "reprogramar"),
    ("despeja el viernes", "despejar"), ("limpia mi agenda de mañana", "despejar"),
    # tareas (resumen)
    ("anota comprar huevos", "tarea"), ("mis pendientes", "TAREAS"), ("borra la tarea 1", "borrar_tarea"),
    ("mueve la tarea 2 al lunes", "editar_tarea"), ("ya pagué la luz", "HECHA"),
    # voz y conversación
    ("cambia tu voz", "VOZ"), ("no me gusta cómo hablas, otra voz", "VOZ"), ("habla más rápido", "VELOCIDAD"),
    ("más despacio por favor", "VELOCIDAD"), ("qué hora es", "HORA"), ("qué día es hoy", "HORA"),
    ("hola jarvis", "SALUDO"), ("gracias", "GRACIAS"), ("adiós jarvis", "DESPEDIDA"), ("quién eres", "QUIEN"),
    ("qué sabes hacer", "AYUDA"),
]
PARAFRASIS_DESARROLLO = PARAFRASIS + PARAFRASIS_TAREAS + PARAFRASIS_GENERAL
