"""Servidor MCP de SchedFlow (stdio). Expone SOLO lecturas + `chat`.

Diseño de seguridad: las escrituras (crear/reprogramar/cancelar) no se exponen como herramientas MCP; un
cliente MCP que quiera agendar debe hablar con `chat`, de modo que SIEMPRE pasan por la FSM, las regex y el
autómata de política (confirmación explícita). Así un cliente MCP (o un LLM con prompt inyectado) no puede
saltarse la confirmación.
"""
from __future__ import annotations

from datetime import date

from .analysis import analyze_text
from .bootstrap import App, build_from_env


def build_tools(app: App) -> dict:
    run = app.runner.call

    def listar_servicios() -> dict:
        """Servicios del negocio con duración y precio."""
        return run("mcp", "listar_servicios", {})

    def consultar_disponibilidad(servicio_id: int, fecha: str, hora_desde: str = "00:00", hora_hasta: str = "24:00") -> dict:
        """Horarios libres de un servicio en una fecha (YYYY-MM-DD)."""
        return run("mcp", "consultar_disponibilidad", {"servicio_id": servicio_id, "fecha": fecha,
                                                       "hora_desde": hora_desde, "hora_hasta": hora_hasta})

    def buscar_horarios(servicio_id: int, desde_fecha: str, n: int = 5) -> dict:
        """Próximos N horarios libres a partir de una fecha."""
        return run("mcp", "buscar_horarios", {"servicio_id": servicio_id, "desde_fecha": desde_fecha, "n": min(n, 20)})

    def listar_citas(correo: str = "", telefono: str = "") -> dict:
        """Citas futuras de un cliente (correo o teléfono)."""
        return run("mcp", "listar_citas", {"correo": correo, "telefono": telefono})

    def listar_tareas() -> dict:
        """Tareas pendientes."""
        return run("mcp", "listar_tareas", {})

    def obtener_hora() -> dict:
        """Hora actual del negocio."""
        return run("mcp", "obtener_hora", {})

    def analizar_texto(texto: str) -> dict:
        """Palabras clave, estados del AFD, fechas/horas extraídas y traza del transductor para un texto."""
        return analyze_text(texto[:500], app.clock.now(), app.agent.classifier)

    def chat(session_id: str, message: str) -> dict:
        """Conversa con el agente (única vía para escribir: pasa por FSM + confirmación)."""
        return app.agent.handle(f"mcp-{session_id[:48]}", message[:500]).as_dict() | {}

    return {f.__name__: f for f in (listar_servicios, consultar_disponibilidad, buscar_horarios, listar_citas,
                                    listar_tareas, obtener_hora, analizar_texto, chat)}


def make_server(app: App):
    try:                                   # SDK 1.x
        from mcp.server.fastmcp import FastMCP as Server
    except ImportError:                    # SDK 2.x
        from mcp.server.mcpserver import MCPServer as Server
    server = Server("schedflow")
    for fn in build_tools(app).values():
        server.tool()(fn)
    return server


def main() -> None:  # pragma: no cover
    make_server(build_from_env()).run()


if __name__ == "__main__":  # pragma: no cover
    main()
