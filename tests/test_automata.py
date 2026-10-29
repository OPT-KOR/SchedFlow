from datetime import date, datetime

import pytest

from schedflow.automata.arbiter import LLMVerdict, arbitrate, decision_table
from schedflow.automata.commands import CommandError, parse_command
from schedflow.automata.formats import validate_date, validate_email, validate_name, validate_phone, validate_time
from schedflow.automata.fsm import build_flows, task_transition
from schedflow.automata.intent import Intent, IntentClassifier
from schedflow.automata.lexer import extract_name, tokenize
from schedflow.automata.nfa_dfa import NFA, KeywordMatcher
from schedflow.automata.pda import extract_first_json, parse_llm_json, validate_schema
from schedflow.automata.policy import PolicyAutomaton
from schedflow.automata.recurrence import detect_recurrence
from schedflow.automata.transducer import DateTimeTransducer

NOW = datetime(2026, 10, 14, 10, 0)  # miércoles
T = DateTimeTransducer()
C = IntentClassifier()


def tr(s):
    return T.run(tokenize(s), NOW)


# ------------------------------------------------------------------ regex
@pytest.mark.parametrize("v,ok", [("a@b.com", True), ("A.B+x@dom.mx", True), ("a@b", False), ("@b.com", False), ("a b@c.com", False)])
def test_email(v, ok):
    assert validate_email(v)[0] is ok


@pytest.mark.parametrize("v,ok,norm", [("5512345678", True, "5512345678"), ("+52 55 1234 5678", True, "5512345678"),
                                       ("12345", False, ""), ("55-1234-567a", False, "")])
def test_phone(v, ok, norm):
    assert validate_phone(v)[:2] == (ok, norm)


def test_date_time_name():
    assert validate_date("2026-02-30")[2] == "fecha_inexistente"
    assert validate_date("26-10-14")[2] == "fecha_formato"
    assert validate_time("24:00")[0] is False and validate_time("09:05")[0] is True
    assert validate_name("Ana López")[0] and not validate_name("123")[0] and not validate_name("A")[0]


# ------------------------------------------------------------------ AFN→AFD
def test_afn_to_afd_subset_construction():
    # (a|b)*abb  — clásico: 4 estados + el sumidero que aparece al leer un símbolo fuera de {a,b}
    nfa = NFA()
    s0 = nfa.start
    nfa.add(s0, "a", s0); nfa.add(s0, "b", s0)
    s1, s2, s3 = nfa.new_state(), nfa.new_state(), nfa.new_state()
    nfa.add(s0, "a", s1); nfa.add(s1, "b", s2); nfa.add(s2, "b", s3)
    nfa.accept[s3] = "ok"
    dfa = nfa.to_dfa()
    assert dfa.accepts("aabb") and dfa.accepts("babb") and not dfa.accepts("abab")
    table = dfa.explore()
    assert table.complete and table.n_states == 5


def test_keyword_matcher_whole_words_only():
    km = KeywordMatcher({"X": ["cita", "mi cita"], "Y": ["no"]})
    assert km.scan("quiero mi cita") == {"X"}
    assert km.scan("agenda citas") == set()           # "citas" no contiene la palabra completa "cita"
    assert km.scan("nota") == set()                    # "no" dentro de "nota" no cuenta
    assert km.scan("No, gracias") == {"Y"}


# ------------------------------------------------------------------ intención
@pytest.mark.parametrize("text,intent", [
    ("quiero agendar una cita", Intent.AGENDAR), ("necesito cita para mañana", Intent.AGENDAR),
    ("cancela mi cita por favor", Intent.CANCELAR), ("quiero reagendar mi cita", Intent.REPROGRAMAR),
    ("cambiar mi cita del martes", Intent.REPROGRAMAR), ("¿qué horarios hay el viernes?", Intent.CONSULTAR_DISP),
    ("mis citas", Intent.CONSULTAR_CITAS), ("anota comprar guantes", Intent.TAREA),
    ("avísame si se libera algo", Intent.LISTA_ESPERA), ("hola", Intent.SALUDO), ("sí", Intent.AFIRMAR),
    ("no gracias", Intent.NEGAR), ("sí, perfecto", Intent.AFIRMAR), ("asdfgh", Intent.DESCONOCIDO),
    ("¿cuánto cuesta un corte?", Intent.INFO_SERVICIOS),
])
def test_intent(text, intent):
    assert C.classify(text).intent is intent


def test_intent_priority_and_implicit():
    a = C.classify("quiero cancelar y agendar otra cita")
    assert a.intent is Intent.CANCELAR and a.ambiguous
    assert C.classify("mañana a las 5", has_slots=True).intent is Intent.AGENDAR
    assert C.classify("es urgente, necesito una cita").urgent


# ------------------------------------------------------------------ lexer
def test_lexer_tokens_and_name():
    kinds = {t.kind: t.text for t in tokenize("Escríbeme a Ana@Mail.com o al 55 1234 5678, el 2026-11-02 a las 3:30 pm")}
    assert kinds["EMAIL"] == "ana@mail.com" and kinds["FECHA_ISO"] == "2026-11-02"
    assert kinds["HORA_COLON"] == "3:30 pm" and kinds["TEL"].replace(" ", "") == "5512345678"
    assert extract_name("hola, me llamo Ana López y quiero cita") == "Ana López"
    assert extract_name("soy Luis") == "Luis" and extract_name("quiero cita") is None


# ------------------------------------------------------------------ transductor
@pytest.mark.parametrize("text,fecha", [
    ("mañana", "2026-10-15"), ("pasado mañana", "2026-10-16"), ("hoy", "2026-10-14"),
    ("el viernes", "2026-10-16"), ("el miércoles", "2026-10-21"), ("este miércoles", "2026-10-14"),
    ("próximo lunes", "2026-10-19"), ("el viernes de la próxima semana", "2026-10-23"),
    ("en 3 semanas", "2026-11-04"), ("dentro de dos días", "2026-10-16"), ("el 20 de noviembre", "2026-11-20"),
    ("1 de noviembre", "2026-11-01"), ("el 5", "2026-11-05"), ("el 20", "2026-10-20"), ("2026-12-01", "2026-12-01"),
    ("15/11", "2026-11-15"), ("3 de enero", "2027-01-03"), ("el 31 de diciembre de 2026", "2026-12-31"),
])
def test_dates(text, fecha):
    d = tr(text).dates
    assert d and d[0].iso() == fecha, tr(text).trace


@pytest.mark.parametrize("text,hora,inferida", [
    ("a las 5", "17:00", True), ("a las 10", "10:00", True), ("a las 5 pm", "17:00", False), ("5pm", "17:00", False),
    ("a las 5 de la tarde", "17:00", False), ("a las 10 de la mañana", "10:00", False), ("15:30", "15:30", False),
    ("3:30 pm", "15:30", False), ("a las 6 y media", "18:30", True), ("a las 6 menos cuarto de la tarde", "17:45", False),
    ("a las 4 y cuarto", "16:15", True), ("a la una", "13:00", True), ("a las 12", "12:00", False),
    ("a las 12 de la noche", "00:00", False), ("mediodía", "12:00", False), ("a las 9 de la noche", "21:00", False),
])
def test_times(text, hora, inferida):
    t = tr(text).times
    assert t and (t[0].value, t[0].inferida) == (hora, inferida), tr(text).trace


def test_manana_ambiguity_and_parte_dia():
    r = tr("mañana por la mañana")
    assert r.dates[0].iso() == "2026-10-15" and r.parte_dia == "manana"
    assert tr("esta tarde").parte_dia == "tarde" and tr("esta tarde").dates[0].iso() == "2026-10-14"
    assert tr("por la noche").rango_hora == ("18:00", "22:00")


def test_ranges_and_roles():
    assert tr("la próxima semana").dates[0].kind == "rango"
    assert tr("el fin de semana").dates[0].start == date(2026, 10, 17)
    r = tr("cambia mi cita del martes para el jueves a las 3:30 pm")
    assert [(d.iso(), d.role) for d in r.dates] == [("2026-10-20", "origen"), ("2026-10-15", "destino")]
    assert tr("cambiarla de las 5 a las 6").times[0].role == "origen"
    assert tr("cambiarla de las 5 a las 6").times[1].role == "destino"


def test_invalid_dates_do_not_crash():
    assert tr("el 31 de febrero").dates == []
    assert tr("2026-13-45").dates == []


# ------------------------------------------------------------------ recurrencia
def test_recurrence_dfa():
    r = detect_recurrence(tokenize("todos los martes a las 5 por 4 semanas"))
    assert (r.freq, r.weekday, r.count) == ("weekly", 1, 4)
    assert [d.isoformat() for d in r.dates(date(2026, 10, 14))][:2] == ["2026-10-20", "2026-10-27"]
    r = detect_recurrence(tokenize("cada dos semanas"))
    assert (r.freq, r.interval) == ("weekly", 2)
    assert detect_recurrence(tokenize("cada mes")).freq == "monthly"
    assert detect_recurrence(tokenize("quiero una cita el martes")) is None
    assert detect_recurrence(tokenize("todos los días durante 3 semanas")).count == 21


def test_monthly_recurrence_clamps_day():
    r = detect_recurrence(tokenize("cada mes por 3 meses"))
    ds = r.dates(date(2026, 1, 31), cap=3)
    assert [d.isoformat() for d in ds] == ["2026-01-31", "2026-02-28", "2026-03-31"]


# ------------------------------------------------------------------ PDA + JSON
def test_pda_extracts_from_noise():
    txt = 'Claro:\n```json\n{"intent":"AGENDAR","x":[1,{"a":"}"}]}\n``` fin'
    b = extract_first_json(txt)
    assert b.ok and b.max_depth == 3
    obj, err = parse_llm_json(txt)
    assert err == "" and obj["x"][1]["a"] == "}"


@pytest.mark.parametrize("bad,err", [('{"a":1', "pda:truncado"), ("sin json", "pda:sin_objeto"), ('{"a":}', "json:valor_invalido"),
                                      ('{"a":1,}', "json:se_esperaba_cadena"), ('{"a" 1}', "json:se_esperaba_:"),
                                      ('{"a":"x\ny"}', "json:control_en_cadena")])
def test_json_errors(bad, err):
    assert parse_llm_json(bad)[1] == err


def test_json_depth_bomb_rejected():
    bomb = '{"a":' + "[" * 50 + "]" * 50 + "}"
    assert parse_llm_json(bomb)[1] == "json:demasiada_profundidad"


def test_schema_validation_drops_bad_fields():
    schema = {"intent": {"enum": ["AGENDAR"]}, "fecha": {"regex": r"\d{4}-\d{2}-\d{2}"}, "conf": {"type": "num", "min": 0, "max": 1}}
    clean, errs = validate_schema({"intent": "agendar", "fecha": "mañana", "conf": 7}, schema, required=("intent",))
    assert clean == {"intent": "AGENDAR", "fecha": None, "conf": None} and set(errs) == {"fecha:regex", "conf:rango"}
    clean, errs = validate_schema({"intent": "DROP TABLE"}, schema, required=("intent",))
    assert clean["intent"] is None and "intent:enum" in errs


# ------------------------------------------------------------------ FSM
def test_all_flows_valid():
    for name, f in build_flows().items():
        assert f.validate() == [], name


def test_fsm_rejects_illegal_transition():
    f = build_flows()["agendar"]
    assert not f.step("INICIO", "AFIRMAR").valid        # no se puede confirmar sin pasar por CONFIRMACION
    assert not f.step("PEDIR_HORA", "OK").valid
    assert f.step("INICIO", "COMPLETO").target == "CONFIRMACION"   # fast path
    assert f.step("CONFIRMACION", "AFIRMAR").target == "EJECUTANDO"
    assert f.step("EJECUTANDO", "NO_DISPONIBLE").target == "ELEGIR_HORARIO"
    assert f.step("FIN_OK", "ABORTAR").valid is False


def test_read_flow_has_no_confirmation_state():
    assert ("INICIO", "COMPLETO") in build_flows()["consultar_citas"].table
    assert build_flows()["consultar_citas"].table[("INICIO", "COMPLETO")] == "EJECUTANDO"


def test_task_fsm():
    assert task_transition("TODO", "IN_PROGRESS") == (True, "iniciar")
    assert task_transition("TODO", "DONE")[0] is False
    assert task_transition("REVIEW", "IN_PROGRESS") == (True, "rechazar")
    assert task_transition("DONE", "TODO") == (True, "reabrir")


# ------------------------------------------------------------------ política
def test_policy_single_use_and_hash_binding():
    p = PolicyAutomaton()
    assert not p.check("crear_cita", {"a": 1}).allowed                 # bloqueado por defecto
    assert p.check("listar_citas", {}).allowed                        # lectura siempre permitida
    p.authorize("crear_cita", {"a": 1}, "CONFIRMADO")
    assert not p.check("crear_cita", {"a": 2}).allowed                 # argumentos distintos
    assert not p.check("crear_cita", {"a": 1}).allowed                 # y la autorización ya se consumió
    p.authorize("crear_cita", {"a": 1}, "CONFIRMADO")
    assert p.check("crear_cita", {"a": 1}).allowed
    assert not p.check("crear_cita", {"a": 1}).allowed                 # un solo uso
    assert not p.check("herramienta_inventada", {}).allowed
    with pytest.raises(ValueError):
        p.authorize("listar_citas", {}, "x")


# ------------------------------------------------------------------ árbitro
def test_arbiter_table():
    rows = {(a, b, c): d for a, b, c, d in decision_table()}
    assert rows[("conoce", "COINCIDE", "-")] == "ACEPTAR"
    assert rows[("no conoce", "DIFIERE", "BAJA")] == "NO_ENTENDIDO"
    assert rows[("no conoce", "NO_DISPONIBLE", "-")] == "NO_ENTENDIDO"


def test_llm_can_never_confirm():
    afd = C.classify("asdf")
    assert arbitrate(afd, LLMVerdict(True, "AFIRMAR", 0.99)).action == "NO_ENTENDIDO"
    assert arbitrate(afd, LLMVerdict(True, "DROP", 0.99)).action == "NO_ENTENDIDO"


# ------------------------------------------------------------------ comandos
def test_commands():
    c = parse_command("/tarea Comprar guantes @viernes")
    assert (c.name, c.title, c.due_text) == ("tarea", "Comprar guantes", "viernes")
    c = parse_command("/estado #3 en progreso".replace(" progreso", "_progreso"))
    assert (c.task_id, c.target_state) == (3, "en_progreso")
    for bad in ("/tarea", "/estado x y", "/borrar", "/ayuda extra"):
        with pytest.raises(CommandError):
            parse_command(bad)
