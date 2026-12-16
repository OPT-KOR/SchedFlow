# Fuentes del video de evidencia (BD)

Scripts con los que se grabó `../SchedFlow_BD_evidencia.mp4`.

- `grabar.js`: graba con Playwright (Chromium, 1920x1080) la app real y la consola SQL dentro de `estudio.html`.
- `intro.frag.html`, `flujo.frag.html`, `notion.frag.html`: intro cinematográfica, diagrama animado LLM → autómata y resumen tipo Notion.
- `guion.json`, `subs.json`, `duraciones.json`: escenas, subtítulos y tiempos.
- `montar.py`: pasa el .webm grabado a .mp4 (H.264, sin audio) y genera el .srt.
- `finalizar.sh`, `pdf.js`, `paginas.py`: regeneran el reporte PDF con índice paginado.
- `demo/`: entorno de la demo (BD aparte, calendario local, sin SMTP ni LLM). `sembrar.py` llena la BD de demo y `servir.py` levanta la API.

Las rutas absolutas dentro de los scripts apuntan a la carpeta temporal donde se grabó; ajústalas antes de volver a usarlos. Requiere `npm install` (playwright-core) y ffmpeg.
