import json, sys, re
from pypdf import PdfReader
pdf, secc, out = sys.argv[1:4]
r = PdfReader(pdf); textos = [re.sub(r"\s+", " ", p.extract_text() or "") for p in r.pages]
res = {}
for num, tit in json.load(open(secc, encoding="utf-8")):
    clave = re.sub(r"\s+", " ", f"{num}. {tit}")[:45]
    for i, t in reversed(list(enumerate(textos, start=1))):   # última aparición: el título, no la línea del índice
        if clave in t:
            res[num] = i; break
json.dump(res, open(out, "w"), indent=0); print(len(res), "de", len(json.load(open(secc, encoding='utf-8'))), "secciones con página;", len(r.pages), "páginas")
