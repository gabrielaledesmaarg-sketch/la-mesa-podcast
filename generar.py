"""La Mesa: convierte cada edición (ediciones/*.json) en un episodio de podcast.

- Martina (A) y Tomás (B) con voces neuronales en español argentino.
- El MP3 se guarda como "release" de GitHub (no engorda el repositorio) y se
  publica en GitHub Pages, en audio/, junto con feed.xml: la app Podcasts
  necesita un audio servido como audio/mpeg y que responda a pedidos HEAD.

Variables de entorno:
  REPO        dueño/repositorio (lo pone GitHub Actions)
  SIN_VOZ=1   prueba local: genera silencio en vez de voces
"""
import asyncio, email.utils, html, json, os, subprocess, sys, tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).parent
REPO = os.environ.get("REPO", "gabrielaledesmaarg-sketch/la-mesa-podcast")
DUENO, NOMBRE = REPO.split("/")
SITIO = f"https://{DUENO}.github.io/{NOMBRE}/"
VOCES = {"A": "es-AR-ElenaNeural", "B": "es-AR-TomasNeural"}
VELOCIDAD = "+4%"
MAX_EPISODIOS = 20
SIN_VOZ = os.environ.get("SIN_VOZ") == "1"
MANIFIESTO = RAIZ / "episodios.json"
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


def lineas(ed):
    """Mismo guion que la app: intro, notas con contexto y debate, breves, cierre."""
    L = [(l["who"], l["text"]) for l in ed.get("intro", [])]
    for i, n in enumerate(ed.get("notas", [])):
        w = "B" if i % 2 else "A"
        otro = "A" if w == "B" else "B"
        L.append((w, f'{n["titulo"]}. {n["resumen"]}'))
        if n.get("contexto"):
            L.append((otro, f'Para entender: {n["contexto"]}'))
        L += [("B" if l.get("who") == "B" else "A", l["text"]) for l in n.get("debate", [])]
    if ed.get("breves"):
        L.append(("B", "Y ahora, en breve."))
        L += [("B", f'{b["titulo"]}. {b["texto"]}') for b in ed["breves"]]
    L += [(l["who"], l["text"]) for l in ed.get("cierre", [])]
    return [(w if w in VOCES else "A", t.strip()) for w, t in L if t and t.strip()]


def ff(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


async def voz(texto, quien, destino):
    if SIN_VOZ:
        ff("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "1", "-q:a", "9", str(destino))
        return
    import edge_tts
    for intento in range(4):
        try:
            await edge_tts.Communicate(texto, VOCES[quien], rate=VELOCIDAD).save(str(destino))
            return
        except Exception as e:  # la conexión a veces se corta: reintentar
            print(f"  reintento {intento + 1}: {e}", file=sys.stderr)
            await asyncio.sleep(3 * (intento + 1))
    raise RuntimeError("No se pudo generar la voz")


async def armar_mp3(ed, salida):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        pausa = tmp / "pausa.wav"
        ff("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.45", str(pausa))
        lista = []
        for k, (quien, texto) in enumerate(lineas(ed)):
            mp3, wav = tmp / f"{k:03d}.mp3", tmp / f"{k:03d}.wav"
            await voz(texto, quien, mp3)
            ff("-i", str(mp3), "-ar", "44100", "-ac", "1", str(wav))
            lista += [wav, pausa]
        (tmp / "lista.txt").write_text("".join(f"file '{p}'\n" for p in lista))
        ff("-f", "concat", "-safe", "0", "-i", str(tmp / "lista.txt"),
           "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
           "-c:a", "libmp3lame", "-b:a", "64k", "-ar", "44100", "-ac", "1", str(salida))


def duracion(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(p)], capture_output=True, text=True, check=True)
    return int(float(r.stdout.strip()))


def titulo_episodio(ed):
    f = datetime.strptime(ed["fecha"], "%Y-%m-%d")
    turno = "tarde" if ed.get("turno") == "tarde" else "mañana"
    return f"{DIAS[f.weekday()].capitalize()} {f.day} de {MESES[f.month - 1]} · {turno}"


def gh(*args):
    subprocess.run(["gh", *args], check=True)


def publicar(etiqueta, mp3, titulo):
    if not SIN_VOZ:
        subprocess.run(["gh", "release", "delete", etiqueta, "--yes", "--cleanup-tag", "-R", REPO],
                       capture_output=True)
        gh("release", "create", etiqueta, str(mp3), "-R", REPO, "--title", titulo,
           "--notes", "Episodio de La Mesa")
    return url_audio(mp3.name)


def url_audio(nombre):
    return f"{SITIO}audio/{nombre}"


def feed(episodios):
    ahora = email.utils.format_datetime(datetime.now(ZoneInfo("Europe/Rome")))
    items = []
    for e in episodios:
        items.append(f"""
  <item>
    <title>{html.escape(e["titulo"])}</title>
    <description>{html.escape(e["descripcion"])}</description>
    <itunes:summary>{html.escape(e["descripcion"])}</itunes:summary>
    <enclosure url="{html.escape(e["url"])}" length="{e["bytes"]}" type="audio/mpeg"/>
    <guid isPermaLink="false">la-mesa-{e["id"]}</guid>
    <pubDate>{e["pubDate"]}</pubDate>
    <itunes:duration>{e["segundos"]}</itunes:duration>
    <itunes:explicit>false</itunes:explicit>
    <itunes:episodeType>full</itunes:episodeType>
  </item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom">
<channel>
  <title>La Mesa</title>
  <link>{SITIO}</link>
  <atom:link href="{SITIO}feed.xml" rel="self" type="application/rss+xml"/>
  <language>es-ar</language>
  <description>Noticias del mundo, leídas y debatidas por Martina y Tomás. Dos ediciones por día.</description>
  <itunes:author>La Mesa</itunes:author>
  <itunes:summary>Noticias del mundo, leídas y debatidas por Martina y Tomás.</itunes:summary>
  <itunes:image href="{SITIO}cover.png"/>
  <image><url>{SITIO}cover.png</url><title>La Mesa</title><link>{SITIO}</link></image>
  <itunes:category text="News"><itunes:category text="Daily News"/></itunes:category>
  <itunes:explicit>false</itunes:explicit>
  <itunes:block>Yes</itunes:block>
  <lastBuildDate>{ahora}</lastBuildDate>{"".join(items)}
</channel>
</rss>
"""


def pagina():
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>La Mesa · Podcast</title>
<style>body{{margin:0;background:#151514;color:#f3f1ec;font:18px/1.5 system-ui,sans-serif;padding:32px 16px}}
main{{max-width:560px;margin:0 auto}}img{{width:100%;max-width:320px;border-radius:16px}}
a.b{{display:inline-block;margin:8px 0;padding:14px 22px;border-radius:999px;background:#e0301e;color:#fff;font-weight:700;text-decoration:none}}
code{{background:#2a2826;padding:4px 8px;border-radius:6px;word-break:break-all}}</style></head>
<body><main><img src="cover.png" alt="La Mesa"><h1>La Mesa, en podcast</h1>
<p>Para suscribirte en el iPhone tocá este botón (abre la app Podcasts):</p>
<p><a class="b" href="podcast://{SITIO.removeprefix("https://")}feed.xml">Suscribirme en Podcasts</a></p>
<p>Si no abre, en la app Podcasts andá a Biblioteca › … › Seguir un programa por URL y pegá:</p>
<p><code>{SITIO}feed.xml</code></p></main></body></html>
"""


async def main():
    man = json.loads(MANIFIESTO.read_text()) if MANIFIESTO.exists() else []
    hechos = {e["id"] for e in man}
    eds = []
    for p in sorted((RAIZ / "ediciones").glob("*.json")):
        ed = json.loads(p.read_text())
        ed.setdefault("id", p.stem)
        if ed.get("fecha") and ed.get("notas"):
            eds.append(ed)
    eds.sort(key=lambda e: (e["fecha"], e.get("hora", "00:00")))
    nuevas = [e for e in eds[-MAX_EPISODIOS:] if e["id"] not in hechos]
    salida = RAIZ / "_audio"
    salida.mkdir(exist_ok=True)
    for ed in nuevas:
        print(f"Generando {ed['id']}…")
        mp3 = salida / f"la-mesa-{ed['id']}.mp3"
        await armar_mp3(ed, mp3)
        titulo = titulo_episodio(ed)
        url = publicar(ed["id"], mp3, titulo)
        hh, mm = (ed.get("hora") or "07:00").split(":")[:2]
        cuando = datetime.strptime(ed["fecha"], "%Y-%m-%d").replace(
            hour=int(hh), minute=int(mm), tzinfo=ZoneInfo("Europe/Rome"))
        desc = ed.get("titular", "") + " · " + " · ".join(n["titulo"] for n in ed["notas"])
        man = [e for e in man if e["id"] != ed["id"]]
        man.append({"id": ed["id"], "titulo": titulo, "descripcion": desc, "url": url,
                    "bytes": mp3.stat().st_size, "segundos": duracion(mp3),
                    "pubDate": email.utils.format_datetime(cuando), "orden": ed["fecha"] + " " + f"{hh}:{mm}"})
        print(f"  listo: {duracion(mp3) // 60} minutos")
    for e in man:  # episodios viejos que apuntaban a la release
        e["url"] = url_audio(f"la-mesa-{e['id']}.mp3")
    man.sort(key=lambda e: e["orden"], reverse=True)
    for viejo in man[MAX_EPISODIOS:]:
        if not SIN_VOZ:
            subprocess.run(["gh", "release", "delete", viejo["id"], "--yes", "--cleanup-tag", "-R", REPO],
                           capture_output=True)
    man = man[:MAX_EPISODIOS]
    MANIFIESTO.write_text(json.dumps(man, ensure_ascii=False, indent=1))
    (RAIZ / "feed.xml").write_text(feed(man))
    (RAIZ / "index.html").write_text(pagina())
    # las ediciones viejas ya no hacen falta en el repositorio
    vigentes = {e["id"] for e in man}
    for p in (RAIZ / "ediciones").glob("*.json"):
        if p.stem not in vigentes and p.stem not in {e["id"] for e in nuevas} and \
                p.stem < min(vigentes, default=""):
            p.unlink()


if __name__ == "__main__":
    asyncio.run(main())
