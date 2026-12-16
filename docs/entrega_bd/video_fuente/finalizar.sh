set -e
R="C:/Users/ramir/AppData/Local/Temp/claude/s/713131951164/scratchpad/rec"
REPO="c:/UNI/Fundamentos de ingeneria de Software/PR_INTEGRADOR/schedflow/schedflow"
O="$REPO/docs/entrega_bd"; PY="$REPO/.venv/Scripts/python"; P="$R/../pdfenv/Scripts/python"
cd "$R"; V=$(ls video/*.webm | head -1)
"$PY" montar.py "$V" "$O/SchedFlow_BD_evidencia.mp4"
cp -f linea.json guion.json "$O/"; cp -f evidencias/* "$O/evidencias/"
cd "$REPO"
"$PY" - <<'PYEOF'
from pathlib import Path
import numpy as np
from PIL import Image
for f in sorted(Path("docs/entrega_bd/evidencias").glob("*.png")):
    if f.name.startswith("estudio_"): continue
    im = Image.open(f).convert("RGB"); a = np.asarray(im).astype(int)
    fondo = a[-12, a.shape[1] // 2]
    dif = (np.abs(a[:, 20:-20] - fondo).sum(axis=2) > 30).any(axis=1)
    filas = np.where(dif)[0]; filas = filas[filas < a.shape[0] - 14]
    alto = min(a.shape[0], int(filas.max()) + 28) if len(filas) else a.shape[0]
    if 200 < alto < a.shape[0] - 40: im.crop((0, 0, a.shape[1], alto)).save(f)
    print(f.name, a.shape[0], "->", alto)
PYEOF
F="$O/Reporte_Evidencias_BD_SchedFlow.pdf"
PYTHONIOENCODING=utf-8 "$PY" "$O/generar_reporte.py" > /dev/null
node "$R/pdf.js" "$O/reporte.html" "$F"
for k in 1 2 3 4; do
  "$P" "$R/paginas.py" "$F" "$O/secciones.json" "$R/p_a.json" > /dev/null
  PYTHONIOENCODING=utf-8 "$PY" "$O/generar_reporte.py" "$R/p_a.json" > /dev/null
  node "$R/pdf.js" "$O/reporte.html" "$F"
  "$P" "$R/paginas.py" "$F" "$O/secciones.json" "$R/p_b.json"
  if diff -q "$R/p_a.json" "$R/p_b.json" > /dev/null; then echo "indice estable $k"; break; fi
done
tr -d '\n' < "$R/p_b.json"; echo; ls -la "$O" | grep -E "pdf|mp4"
