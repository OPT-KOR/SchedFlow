import json, subprocess, sys, wave
from pathlib import Path
import numpy as np
R = Path(__file__).parent
video, salida = sys.argv[1], sys.argv[2]
linea = json.loads((R / "linea.json").read_text())
dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video]).decode().strip())
# sin voz: sólo video con subtítulos quemados (+ .srt aparte)
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", video, "-map", "0:v", "-c:v", "libx264", "-preset", "medium",
                "-crf", "22", "-pix_fmt", "yuv420p", "-r", "25", "-an", "-movflags", "+faststart", salida], check=True)
print("ok", salida, round(dur / 60, 2), "min")

# subtítulos .srt (los mismos que se ven quemados en el video)
subs = json.loads((R / "subs.json").read_text(encoding="utf-8"))
def ts(x):
    ms = int(round(x * 1000)); return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
n, out = 0, []
for x in linea:
    for a, b, t in subs.get(x["id"], []):
        n += 1; out.append(f"{n}\n{ts(x['inicio'] + 0.35 + a)} --> {ts(x['inicio'] + 0.35 + b + 0.1)}\n{t}\n")
Path(salida).with_suffix(".srt").write_text("\n".join(out), encoding="utf-8")
print("srt", n, "subtítulos")
