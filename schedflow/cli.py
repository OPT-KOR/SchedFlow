"""Línea de comandos:  python -m schedflow.cli <comando>

  chat [--debug]        conversar por texto
  voz                   conversar por voz (faster-whisper + TTS local)
  analizar "texto"      palabras clave, estados del AFD, fechas/horas y traza del transductor
  sfl "LINEA" [--tabla] analiza una instrucción SFL con el léxico y el AFD
  automatas             tablas de transición del AFD (muestra) y diagramas Mermaid de las FSM
  serve [--port 8000]   API web + chat + panel admin
  mcp                   servidor MCP (stdio)
  evaluar [--n 400]     genera un dataset sintético y evalúa el AFD de intención
  sync / recordatorios  tareas de mantenimiento (cron)
  turnos [--fallos]     bitácora de conversación (logs/turnos.jsonl): últimos turnos o sólo los que fallaron
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def _pipeline(r) -> str:
    """Traza de un turno en pasos legibles (para la demo): qué propuso el LLM y qué decidieron los autómatas."""
    s, out = r.trace.get("sfl"), []
    if s:
        llm = s.get("llm", {})
        out.append(f"  [1] LLM ({llm.get('ms')} ms)  → {llm.get('linea') or llm.get('error')}")
        a = s.get("analisis")
        if a:
            out.append(f"  [2] léxico      {' '.join(a['tokens'])}" if a["tokens"] else "  [2] léxico      (sin tokens)")
            out.append(f"      AFD         {' → '.join(a['estados'])}")
            out.append("      resultado   ACEPTADA" if a["aceptada"] else
                       f"      resultado   RECHAZADA {a['error']}" + (f"  esperaba: {', '.join(a['esperados'])}" if a.get("esperados") else ""))
        v = s.get("validacion")
        if v:
            out.append(f"  [3] validador   {'OK' if v['ok'] else 'FALLA'}  → {v['instruccion']}")
            for x in (v.get("avisos") or []) + (v.get("errores") or []):
                out.append(f"      · {x}")
        if s.get("orden"):
            out.append(f"  [4] orden compilada  «{s['orden']}»")
        out.append(f"  [5] decisión    {s.get('decision')}")
    herr = r.trace.get("herramientas") or []
    out.append("  [6] herramientas " + (", ".join(f"{h['herramienta']}({'ok' if h.get('ok') else 'no'})" for h in herr) or "ninguna"))
    out.append(f"      FSM         flujo={r.flujo} estado={r.estado}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    # la consola de Windows usa cp1252: sin esto «→», «✔» o emojis truenan al imprimir
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="schedflow", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("chat"); c.add_argument("--debug", action="store_true", help="muestra el pipeline LLM → SFL → AFD → validador → FSM")
    c.add_argument("--json", action="store_true", help="traza completa en una línea JSON")
    sub.add_parser("voz")
    a = sub.add_parser("analizar"); a.add_argument("texto")
    sub.add_parser("automatas")
    sf = sub.add_parser("sfl", help="analiza UNA instrucción SFL con el léxico y el AFD (sin LLM)")
    sf.add_argument("linea", nargs="?", default=""); sf.add_argument("--tabla", action="store_true")
    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=8000); s.add_argument("--host", default="127.0.0.1")
    sub.add_parser("mcp")
    e = sub.add_parser("evaluar"); e.add_argument("--n", type=int, default=400); e.add_argument("--export", help="ruta .jsonl para fine-tuning"); e.add_argument("--holdout", action="store_true", help="usar las frases escritas a mano (conjunto honesto)")
    e.add_argument("--parafrasis", action="store_true", help="banco de paráfrasis de punta a punta (desarrollo + prueba)")
    sub.add_parser("sync"); sub.add_parser("recordatorios")
    tu = sub.add_parser("turnos"); tu.add_argument("--n", type=int, default=40); tu.add_argument("--fallos", action="store_true")
    tu.add_argument("--sesion"); tu.add_argument("--desde", help="AAAA-MM-DD[THH:MM]")
    sub.add_parser("seed", help="vuelve a cargar config/negocio*.json (SCHEDFLOW_NEGOCIO) en la BD existente")
    args = ap.parse_args(argv)

    if args.cmd == "sfl":                  # no necesita la app (ni BD ni LLM)
        from .automata import sfl
        if args.tabla:
            for q, lab, sym, d in sfl.tabla_transiciones():
                print(f"{q:>4}  {lab:<42} --{sym}--> {d}{'  ✓' if d in sfl.DFA.aceptacion else ''}")
            return 0
        a = sfl.analizar(args.linea)
        print(f"tokens   {' '.join(f'{t.categoria}:{t.valor}' for t in a.tokens) or '—'}")
        print(f"AFD      {' → '.join(a.recorrido) or '—'}")
        if a.ok:
            print(f"ACEPTADA  comando={a.instruccion.comando.clave}  parámetros={a.instruccion.params}")
            return 0
        print(f"RECHAZADA  {a.error.fase}:{a.error.codigo}" + (f" ({a.error.detalle})" if a.error.detalle else ""))
        if a.esperados:
            print(f"se esperaba: {', '.join(a.esperados)}")
        return 1

    from .bootstrap import build_from_env
    app = build_from_env()

    if args.cmd == "chat":
        print(f"{app.catalog.perfil()['nombre']} — escribe 'salir' para terminar.")
        while True:
            try:
                msg = input("tú> ").strip()
            except (EOFError, KeyboardInterrupt):
                return 0
            if msg.lower() in ("salir", "exit", "quit"):
                return 0
            r = app.agent.handle("cli", msg)
            print(f"bot> {r.text}")
            if args.json:
                print("     ", json.dumps({"flujo": r.flujo, "estado": r.estado, **r.trace}, ensure_ascii=False, default=str))
            elif args.debug:
                print(_pipeline(r))
    if args.cmd == "voz":
        from .voice.loop import VoiceSession
        from .voice.stt import MicRecorder, WhisperSTT
        piper = os.getenv("PIPER_MODEL")
        if piper:
            from .voice.tts import PiperTTS
            tts = PiperTTS(piper)
        else:
            from .voice.tts import Pyttsx3TTS
            tts = Pyttsx3TTS()
        VoiceSession(app.agent, WhisperSTT(os.getenv("WHISPER_MODEL", "base"), device=os.getenv("WHISPER_DEVICE", "cpu"), compute_type=os.getenv("WHISPER_COMPUTE", "int8")), tts, MicRecorder()).run()
        return 0
    if args.cmd == "analizar":
        from .analysis import analyze_text
        print(json.dumps(analyze_text(args.texto, app.clock.now(), app.agent.classifier), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "automatas":
        for name, fsm in app.agent.flows.items():
            print(f"\n### FSM «{name}» ({len(fsm.states)} estados, {len(fsm.table)} transiciones)\n{fsm.to_mermaid()}")
        print("\n### AFD de intención (muestra de la tabla)")
        tbl = app.agent.classifier.matcher.dfa.explore(limit=40)
        print(tbl.format(max_rows=12))
        return 0
    if args.cmd == "serve":
        import uvicorn
        from .api import create_api
        uvicorn.run(create_api(app, voice=True), host=args.host, port=args.port)
        return 0
    if args.cmd == "mcp":
        from .mcp_server import make_server
        make_server(app).run()
        return 0
    if args.cmd == "evaluar":
        from .eval.dataset import evaluate, export_finetune_jsonl, generate
        data = generate(args.n)
        if args.parafrasis:
            from datetime import datetime
            from .bootstrap import ROOT, build_app
            from .eval.parafrasis import PARAFRASIS_DESARROLLO, PARAFRASIS_PRUEBA, evaluate_agent
            from .services.clock import FixedClock
            cfg = json.loads((ROOT / "config" / "negocio.local.json").read_text(encoding="utf-8"))                 if (ROOT / "config" / "negocio.local.json").exists() else str(ROOT / "config" / "negocio.ejemplo.json")
            backend = app.agent.llm.backend if app.agent.llm else None
            mk = lambda: build_app(negocio=cfg, clock=FixedClock(datetime(2026, 10, 14, 10, 0)), llm_backend=backend,
                                   llm_mode=app.agent.llm_mode if backend else "off")      # BD en memoria: no toca la real
            for nombre, datos in (("desarrollo", PARAFRASIS_DESARROLLO), ("prueba", PARAFRASIS_PRUEBA)):
                res = evaluate_agent(mk, datos)
                print(f"{nombre}: exactitud={res['exactitud']} con_confirmacion={res['con_confirmacion']} n={res['n']}")
                for f in res["fallos"]:
                    print(f"   «{f['frase']}» esperado={f['esperado']} obtuvo={f['obtuvo']}")
            return 0
        if args.holdout:
            from .eval.dataset import evaluate_pipeline
            from .eval.holdout import HOLDOUT
            print("AFD solo:", json.dumps(evaluate(app.agent.classifier, HOLDOUT), ensure_ascii=False, indent=2))
            if app.agent.llm:
                print("AFD + LLM + árbitro:", evaluate_pipeline(app.agent.classifier, app.agent.llm, HOLDOUT,
                                                                app.agent.corrector))
            else:
                print("(Define SCHEDFLOW_LLM_MODE=assist y SCHEDFLOW_LLM=ollama para medir también con el LLM.)")
            return 0
        rep = evaluate(app.agent.classifier, data)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        if args.export:
            export_finetune_jsonl(data, args.export)
            print(f"exportado: {args.export}")
        return 0
    if args.cmd == "turnos":
        from .turnlog import fmt_event, looks_failed
        evs = app.agent.turnlog.read() if app.agent.turnlog else []
        if args.sesion:
            evs = [e for e in evs if e.get("sesion") == args.sesion]
        if args.desde:
            evs = [e for e in evs if (e.get("ts") or "") >= args.desde]
        if args.fallos:
            evs = [e for e in evs if looks_failed(e)]
        total = len(evs)
        for e in evs[-args.n:]:
            why = looks_failed(e)
            print(fmt_event(e) + (f"\n   ⚠ {'; '.join(why)}" if why else ""))
        print(f"\n{min(total, args.n)} de {total} eventos" + (" con señales de fallo" if args.fallos else ""))
        return 0
    if args.cmd == "seed":
        from .bootstrap import ROOT
        from .seed import seed_from_file
        seed_from_file(app.db, os.getenv("SCHEDFLOW_NEGOCIO", str(ROOT / "config" / "negocio.ejemplo.json")))
        print("perfil cargado:", app.catalog.perfil()["nombre"])
        return 0
    if args.cmd == "sync":
        print(app.booking.sync_pending(), app.tasks.sync_pending())
        return 0
    if args.cmd == "recordatorios":
        print({"enviados": app.booking.send_due_reminders()})
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
