#!/usr/bin/env python3
"""
Vastgoedchecker — lichte server ZONDER externe pakketten (alleen Python-stdlib).
Start altijd, ongeacht Python-versie (geen shapely/pyproj/fastapi nodig).

  python serve.py            # poort 8750
  python serve.py 8123       # andere poort

Levert:
  /                          -> web/static/app-online.html (kaart + data ingesloten)
  /tiles/<laag>/<z>/<x>/<y>  -> PDOK-tegels via same-origin proxy (geen CORS)
  GET/POST /api/settings     -> API-keys in geheugen (niet op schijf)
  POST /api/ophalen          -> open BAG+perceel; eigenaar/voordeuren als key gezet
  POST /api/kadaster/pdf     -> parse Eigendomsinformatie-PDF (indien pdf-tool aanwezig)
"""
import sys, os, json, ssl, re, subprocess, tempfile, time
import urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "web" / "static"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", "8750"))

RUNTIME = {}  # api-keys / instellingen (alleen in geheugen)
COMMENTS_FILE = ROOT / "data" / "comments.json"  # jouw opmerkingen per woning (lokaal op schijf)

def _load_comments():
    try: return json.loads(COMMENTS_FILE.read_text("utf-8"))
    except Exception: return {}

def _save_comments(d):
    try:
        COMMENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        COMMENTS_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")
        return True
    except Exception: return False

FAVORIETEN_FILE = ROOT / "data" / "favorieten.json"  # jouw favoriete panden/kavels (lokaal op schijf)

def _load_favs():
    try: return json.loads(FAVORIETEN_FILE.read_text("utf-8"))
    except Exception: return {}

def _save_favs(d):
    try:
        FAVORIETEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        FAVORIETEN_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")
        return True
    except Exception: return False

AFGEKEURD_FILE = ROOT / "data" / "afgekeurd.json"  # panden/kavels die je gecheckt hebt en afvallen (lokaal op schijf)

def _load_rejects():
    try: return json.loads(AFGEKEURD_FILE.read_text("utf-8"))
    except Exception: return {}

def _save_rejects(d):
    try:
        AFGEKEURD_FILE.parent.mkdir(parents=True, exist_ok=True)
        AFGEKEURD_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")
        return True
    except Exception: return False

# API-keys/instellingen die tussen herstarts bewaard blijven (LOKAAL op jouw pc,
# gitignored -> gaat nooit naar GitHub). Alleen deze velden worden opgeslagen.
SETTINGS_FILE = ROOT / "data" / "settings.local.json"
PERSIST_KEYS = ("claude_key", "claude_model", "bag_key",
                "eigenaar_provider", "eigenaar_base", "eigenaar_path", "eigenaar_key")

def _load_settings_into_runtime():
    try:
        d = json.loads(SETTINGS_FILE.read_text("utf-8"))
        for k in PERSIST_KEYS:
            if d.get(k): RUNTIME[k] = d[k]
    except Exception:
        pass

def _save_settings():
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        d = {k: RUNTIME[k] for k in PERSIST_KEYS if RUNTIME.get(k)}
        SETTINGS_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")
        return True
    except Exception:
        return False

BAG = "https://api.pdok.nl/kadaster/bag/ogc/v2"
BRK = "https://api.pdok.nl/kadaster/brk-kadastrale-kaart/ogc/v1"
RCE = "https://api.pdok.nl/rce/beschermde-gebieden-cultuurhistorie/ogc/v1"  # open rijksmonumenten
BAG_API = "https://api.bag.kadaster.nl/lvbag/individuelebevragingen/v2"
TILE_SRC = {
    "brt":   ("https://service.pdok.nl/brt/achtergrondkaart/wmts/v2_0/standaard/EPSG:3857/{z}/{x}/{y}.png", "image/png"),
    "ortho": ("https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0/Actueel_ortho25/EPSG:3857/{z}/{x}/{y}.jpeg", "image/jpeg"),
}

# SSL: op de gebruikers-pc de systeem-certificaten; in een proxy-omgeving evt. een CA-bundle.
_CTX = ssl.create_default_context()
_cabundle = os.environ.get("REQUESTS_CA_BUNDLE") or "/root/.ccr/ca-bundle.crt"
if os.path.exists(_cabundle):
    try: _CTX.load_verify_locations(_cabundle)
    except Exception: pass


def http_get(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type", "")
    except Exception as e:  # noqa
        return 0, str(e).encode(), ""


def http_post_json(url, headers, payload, timeout=180):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:  # noqa
        return 0, str(e).encode()


# ---------- pure-python geometrie ----------
def _ring_contains(x, y, ring):
    inside = False; n = len(ring); j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]; xj, yj = ring[j][0], ring[j][1]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-18) + xi):
            inside = not inside
        j = i
    return inside

def _geom_contains(x, y, geom):
    t = geom.get("type"); c = geom.get("coordinates")
    if t == "Polygon":
        return _ring_contains(x, y, c[0]) and not any(_ring_contains(x, y, h) for h in c[1:])
    if t == "MultiPolygon":
        return any(_ring_contains(x, y, p[0]) and not any(_ring_contains(x, y, h) for h in p[1:]) for p in c)
    return False

def _centroid(geom):
    pts = []
    def walk(c):
        if c and isinstance(c[0], (int, float)): pts.append(c)
        else:
            for x in c: walk(x)
    walk(geom.get("coordinates", []))
    if not pts: return None
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

def _pick(features, lon, lat):
    best, bd = None, 1e18
    for f in features:
        g = f.get("geometry") or {}
        if _geom_contains(lon, lat, g):
            return f
        c = _centroid(g)
        if c:
            d = (c[0] - lon) ** 2 + (c[1] - lat) ** 2
            if d < bd: best, bd = f, d
    return best


# ---------- open data ----------
def _bbox(lon, lat, h=0.00014):
    return f"{lon-h},{lat-h},{lon+h},{lat+h}"

def bag_op_punt(lon, lat):
    out = {"pand": None, "verblijfsobjecten": [], "aantal_verblijfsobjecten": 0}
    st, body, _ = http_get(f"{BAG}/collections/pand/items?f=json&limit=25&bbox={_bbox(lon,lat)}")
    if st == 200:
        try:
            f = _pick(json.loads(body).get("features", []), lon, lat)
            if f:
                p = f["properties"]
                out["pand"] = {"id": p.get("identificatie"),
                               "bouwjaar": p.get("oorspronkelijk_bouwjaar") or p.get("bouwjaar"),
                               "status": p.get("status")}
        except Exception: pass
    st, body, _ = http_get(f"{BAG}/collections/verblijfsobject/items?f=json&limit=100&bbox={_bbox(lon,lat)}")
    if st == 200:
        try:
            vbos = []
            for f in json.loads(body).get("features", []):
                p = f["properties"]; d = p.get("gebruiksdoel")
                vbos.append({"oppervlakte": p.get("oppervlakte"),
                             "gebruiksdoel": ", ".join(d) if isinstance(d, list) else d,
                             "status": p.get("status")})
            out["verblijfsobjecten"] = vbos; out["aantal_verblijfsobjecten"] = len(vbos)
        except Exception: pass
    return out

def perceel_op_punt(lon, lat):
    st, body, _ = http_get(f"{BRK}/collections/perceel/items?f=json&limit=25&bbox={_bbox(lon,lat)}")
    if st != 200:
        return None
    try:
        f = _pick(json.loads(body).get("features", []), lon, lat)
        if not f: return None
        p = f["properties"]; gem = p.get("kadastrale_gemeente_waarde"); sec = p.get("sectie"); nr = p.get("perceelnummer")
        return {"aanduiding": (f"{gem} {sec} {nr}" if gem else None), "grootte_m2": p.get("kadastrale_grootte_waarde"),
                "kadastrale_gemeente": gem, "sectie": sec, "perceelnummer": nr}
    except Exception:
        return None


# ---------- BAG-API (voordeuren) ----------
def bag_voordeuren(pand_id, key):
    if not key or not pand_id:
        return {"status": "geen_bag_key" if not key else "geen_pand_id"}
    h = {"X-Api-Key": key, "Accept": "application/hal+json", "Accept-Crs": "epsg:28992"}
    st, body, _ = http_get(f"{BAG_API}/adressen?pandIdentificatie={pand_id}&pageSize=100", headers=h)
    if st in (401, 403):
        return {"status": "geen_toegang", "http": st}
    if st != 200:
        return {"status": "fout", "http": st, "toelichting": body.decode("utf-8", "replace")[:200]}
    try:
        adr = (json.loads(body).get("_embedded") or {}).get("adressen", []) or []
    except Exception:
        return {"status": "fout"}
    out = [{"adres": " ".join(str(x) for x in [a.get("openbareRuimteNaam"), a.get("huisnummer"),
            a.get("huisletter") or "", a.get("huisnummertoevoeging") or ""] if x),
            "postcode": a.get("postcode")} for a in adr]
    return {"status": "ok", "aantal_adressen": len(out), "adressen": out}


# ---------- eigenaar-API ----------
def eigenaar(ident):
    prov = (RUNTIME.get("eigenaar_provider") or "").lower()
    if prov in ("", "none"):
        return {"status": "niet_geconfigureerd",
                "toelichting": "Eigenaar-API niet ingesteld (⚙️), of laad een Eigendomsinformatie-PDF in."}
    base = (RUNTIME.get("eigenaar_base") or "").rstrip("/")
    if not base:
        return {"status": "fout", "toelichting": "basis-URL eigenaar-API ontbreekt (⚙️)."}
    path = (RUNTIME.get("eigenaar_path") or "/{id}").replace("{id}", urllib.parse.quote(ident, safe=""))
    h = {"Accept": "application/json"}
    if RUNTIME.get("eigenaar_key"):
        h["x-api-key"] = RUNTIME["eigenaar_key"]
    st, body, _ = http_get(base + path, headers=h)
    if st in (401, 403): return {"status": "geen_toegang", "http": st}
    if st == 404: return {"status": "niet_gevonden"}
    if st != 200: return {"status": "fout", "http": st, "toelichting": body.decode("utf-8","replace")[:200]}
    try:
        return {"status": "ok", "ruw": json.loads(body)}
    except Exception:
        return {"status": "fout", "toelichting": "geen JSON"}


def monument_op_punt(lon, lat, footprint=None):
    """Monumentstatus uit het OPEN rijksmonumentenregister (RCE/PDOK) — los van Kadaster.
    Accuraat: monumentpunt in de pand-footprint; anders dicht bij het klikpunt."""
    res = {"rijksmonument": False, "beschermd_gezicht": False,
           "bron": "RCE/PDOK — open rijksmonumentenregister"}
    if footprint is None:
        st, body, _ = http_get(f"{BAG}/collections/pand/items?f=json&limit=25&bbox={_bbox(lon,lat)}")
        if st == 200:
            try:
                pf = _pick(json.loads(body).get("features", []), lon, lat)
                if pf:
                    footprint = pf.get("geometry")
            except Exception: pass
    st, body, _ = http_get(f"{RCE}/collections/rce_inspire_points/items?f=json&limit=120&bbox={_bbox(lon,lat,0.0004)}")
    if st == 200:
        try:
            for f in json.loads(body).get("features", []):
                if "rijksmonument" not in (f["properties"].get("namespace") or ""):
                    continue
                c = _centroid(f.get("geometry") or {})
                if not c:
                    continue
                hit = (_geom_contains(c[0], c[1], footprint) if footprint
                       else (((c[0]-lon)**2 + (c[1]-lat)**2) ** 0.5 < 0.00018))
                if hit:
                    res["rijksmonument"] = True
                    res["rijksmonument_id"] = f["properties"].get("localid"); break
        except Exception: pass
    st, body, _ = http_get(f"{RCE}/collections/rce_inspire_polygons/items?f=json&limit=20&bbox={_bbox(lon,lat)}")
    if st == 200:
        try:
            for f in json.loads(body).get("features", []):
                if "stadsendorpsgezicht" in (f["properties"].get("namespace") or "") and _geom_contains(lon, lat, f.get("geometry") or {}):
                    res["beschermd_gezicht"] = True
                    res["beschermd_gezicht_naam"] = f["properties"].get("text"); break
        except Exception: pass
    return res


def ophalen(lon, lat, adres=None):
    bag = bag_op_punt(lon, lat)
    perceel = perceel_op_punt(lon, lat)
    monument = monument_op_punt(lon, lat)
    bag_off = None
    pand_id = (bag.get("pand") or {}).get("id")
    if RUNTIME.get("bag_key") and pand_id:
        bag_off = bag_voordeuren(pand_id, RUNTIME["bag_key"])
    ident = adres or (perceel or {}).get("aanduiding") or f"{lat:.6f},{lon:.6f}"
    eig = eigenaar(ident) if (RUNTIME.get("eigenaar_provider") or "").lower() not in ("", "none") else \
        {"status": "niet_geconfigureerd", "toelichting": "Eigenaar-API niet ingesteld — ⚙️ of PDF inladen."}
    return {"bag": bag, "bag_officieel": bag_off, "perceel": perceel, "monument": monument,
            "eigenaar": eig, "eigenaar_identifier": ident}


# ---------- PDF (Eigendomsinformatie) ----------
def _pypdf_reader(mag_installeren=True):
    """Geeft pypdf.PdfReader terug; installeert pypdf eenmalig automatisch indien nodig.
    pypdf is pure Python, dus na één keer installeren (internet nodig) werkt het offline."""
    try:
        import pypdf  # type: ignore
        return pypdf.PdfReader
    except Exception:
        pass
    if not mag_installeren:
        return None
    print("  pypdf niet gevonden — eenmalig installeren (heeft internet nodig)…")
    # Twee pogingen: --user (systeem-Python, geen admin nodig) en gewoon (venv/schrijfrechten).
    for args in (["--user", "--quiet", "pypdf"], ["--quiet", "pypdf"]):
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install"] + args,
                               capture_output=True, timeout=180)
            import site, importlib
            for sp in ([site.getusersitepackages()] if hasattr(site, "getusersitepackages") else []):
                if sp and sp not in sys.path:
                    sys.path.insert(0, sp)
            importlib.invalidate_caches()
            import pypdf  # type: ignore
            print("  pypdf geïnstalleerd ✓")
            return pypdf.PdfReader
        except Exception:
            continue
    print("  pypdf installeren mislukt (geen internet?).")
    return None

def _pdf_text(path):
    # 1) pdftotext (poppler) indien aanwezig
    try:
        r = subprocess.run(["pdftotext", "-q", path, "-"], capture_output=True, timeout=30)
        if r.stdout.strip():
            return r.stdout.decode("utf-8", "replace")
    except Exception:
        pass
    # 2) pypdf (wordt zo nodig automatisch geïnstalleerd)
    Reader = _pypdf_reader()
    if Reader is None:
        return None
    try:
        return "\n".join((pg.extract_text() or "") for pg in Reader(path).pages)
    except Exception:
        return None

def _m(pat, t, f=0):
    mm = re.search(pat, t, f); return mm.group(1).strip() if mm else None

def parse_eigendom(t):
    t = t.replace(" ", " ")
    obj = {"aanduiding": _m(r"Kadastrale aanduiding\s+(.+)", t),
           "bag_id": _m(r"BAG identificatie\s+([0-9]+)", t),
           "omschrijving": _m(r"Omschrijving\s+(.+)", t),
           "koopjaar": _m(r"Koopjaar\s+([0-9]{4})", t)}
    g = _m(r"Kadastrale grootte\s+([0-9\.]+)\s*m", t)
    if g: obj["grootte_m2"] = int(g.replace(".", ""))
    ks = _m(r"Koopsom\s*[€\s]*([0-9\.]+)", t)
    if ks: obj["koopsom_eur"] = int(ks.replace(".", ""))
    ml = re.search(r"Locatie\s+(.+?)\n\s*([0-9]{4}\s?[A-Z]{2}\s+.+)", t)
    if ml: obj["adres"] = ml.group(1).strip() + ", " + re.sub(r"\s+", " ", ml.group(2)).strip()
    low = t.lower()
    monument = {"rijksmonument": "rijksmonumentenregister" in low or ("erfgoedwet" in low and "monument" in low)}
    rechten = []
    sec = t[t.find("RECHTEN"):] if "RECHTEN" in t else t
    rt = _m(r"\n\s*\d+\s+((?:Eigendom|Erfpacht|Opstal|Vruchtgebruik)[^\n]*)", sec) or "Eigendom"
    for blk in re.split(r"(?=Naam gerechtigde)", sec):
        if "Naam gerechtigde" not in blk: continue
        naam = _m(r"Naam gerechtigde\s+(.+)", blk)
        if not naam: continue
        padres = None
        ma = re.search(r"\n\s*Adres\s+(.+?)\n\s*([0-9]{4}\s?[A-Z]{2}\s+.+)", blk)
        if ma: padres = ma.group(1).strip() + ", " + re.sub(r"\s+", " ", ma.group(2)).strip()
        bedrijf = bool(re.search(r"\b(B\.?V\.?|N\.?V\.?|Stichting|Holding|Beheer|V\.?O\.?F\.?)\b", naam, re.I))
        rechten.append({"recht": rt, "naam": naam, "type": "rechtspersoon" if bedrijf else "natuurlijk_persoon",
                        "adres": padres, "kvk": _m(r"(?:KvK)[^\d]*([0-9]{8})", blk),
                        "aandeel": _m(r"Aandeel\s+([0-9]+/[0-9]+)", blk)})
    return {"object": obj, "monument": monument, "rechten": rechten, "bron": "Kadaster Eigendomsinformatie"}


# ---------- AI-samenvatting (Claude API + web search) ----------
ANTHROPIC_API = "https://api.anthropic.com/v1/messages"

def claude_samenvatting(info):
    """Haalt via de Claude API (met web search) een beknopte NL-samenvatting op van één locatie.
    Stuurt UITSLUITEND open locatiegegevens mee — geen persoonlijke gegevens van de gebruiker."""
    key = RUNTIME.get("claude_key")
    if not key:
        return {"status": "geen_key",
                "toelichting": "Stel eerst je Anthropic/Claude API-key in via ⚙️ Instellingen "
                               "(key komt alleen in het geheugen van de server, niet op schijf)."}
    feiten = []
    for label, val in [
        ("Type project", info.get("titel")),
        ("Gemeente/regio", info.get("regio")),
        ("Adres", info.get("adres")),
        ("Bestemming (zone)", info.get("bestemming")),
        ("Bestemmingsomschrijving", info.get("bestemming_naam")),
        ("Oppervlakte", info.get("oppervlakte")),
        ("Plan-ID (IMRO)", info.get("planid")),
        ("Coördinaten (lat,lon)", (f"{info.get('lat')},{info.get('lon')}" if info.get("lat") else None)),
    ]:
        if val:
            feiten.append(f"- {label}: {val}")
    feitenblok = "\n".join(feiten) or "- (weinig bekende gegevens)"
    links = []
    if info.get("rp_url"): links.append(f"Ruimtelijkeplannen: {info['rp_url']}")
    if info.get("ow_url"): links.append(f"Omgevingsloket: {info['ow_url']}")
    linkblok = ("\n\nRelevante plan-links:\n" + "\n".join(links)) if links else ""

    prompt = (
        "Je bent een assistent voor een Nederlandse vastgoedinvesteerder die kansen zoekt "
        "(splitsen, herontwikkelen, lege bouwkavels, maatschappelijk vastgoed). "
        "Hieronder staan de bekende OPEN gegevens van één locatie. Zoek op het web naar "
        "aanvullende, actuele informatie over deze locatie en maak een beknopte samenvatting in het Nederlands.\n\n"
        f"Bekende gegevens:\n{feitenblok}{linkblok}\n\n"
        "Behandel, voor zover je iets kunt vinden:\n"
        "1. Wat staat/stond hier (huidig gebruik of pand)?\n"
        "2. Wat is planologisch toegestaan (bestemming) en zijn er plannen of wijzigingen?\n"
        "3. Recent nieuws, bekendmakingen, te koop/te huur, ontwikkelingen.\n"
        "4. Kansen en aandachtspunten voor een investeerder (splitsbaarheid, transformatie, risico's).\n\n"
        "Schrijf 4–8 korte zinnen of bullets. Wees eerlijk als er weinig te vinden is — verzin niets. "
        "Noem bij concrete feiten kort de bron."
    )
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    messages = [{"role": "user", "content": prompt}]
    stukken, bronnen = [], []
    model = None; tok_in = 0; tok_out = 0
    for _ in range(4):  # pause_turn-continuaties tijdens web search afhandelen
        payload = {
            "model": RUNTIME.get("claude_model") or "claude-opus-5-5",
            "max_tokens": 3000,
            "output_config": {"effort": "low"},
            "tools": [{"type": "web_search_20260209", "name": "web_search", "max_uses": 5}],
            "messages": messages,
        }
        st, body = http_post_json(ANTHROPIC_API, headers, payload, timeout=180)
        if st in (401, 403):
            return {"status": "geen_toegang",
                    "toelichting": f"API-key ongeldig of geen toegang (HTTP {st})."}
        if st == 0:
            return {"status": "fout",
                    "toelichting": "Geen verbinding met api.anthropic.com: " + body.decode("utf-8", "replace")[:200]}
        if st != 200:
            return {"status": "fout", "http": st, "toelichting": body.decode("utf-8", "replace")[:300]}
        try:
            resp = json.loads(body)
        except Exception:
            return {"status": "fout", "toelichting": "geen JSON van API"}
        model = resp.get("model")
        u = resp.get("usage") or {}
        tok_in += u.get("input_tokens") or 0; tok_out += u.get("output_tokens") or 0
        content = resp.get("content", []) or []
        for blk in content:
            if blk.get("type") == "text":
                stukken.append(blk.get("text", ""))
                for c in (blk.get("citations") or []):
                    url = c.get("url")
                    if url and url not in [b["url"] for b in bronnen]:
                        bronnen.append({"url": url, "titel": c.get("title") or url})
        sr = resp.get("stop_reason")
        if sr == "pause_turn":
            messages.append({"role": "assistant", "content": content})
            continue
        if sr == "refusal":
            return {"status": "geweigerd", "toelichting": "De AI heeft deze vraag geweigerd."}
        break
    tekst = "".join(stukken).strip()
    if not tekst:
        return {"status": "leeg", "toelichting": "Geen samenvatting ontvangen."}
    return {"status": "ok", "samenvatting": tekst, "bronnen": bronnen, "model": model,
            "tokens": {"in": tok_in, "out": tok_out}}


# ---------- HTTP-handler ----------
class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str): body = body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def _file(self, path, ctype, extra=None):
        if not path.exists(): return self._send(404, b"not found", "text/plain")
        data = path.read_bytes(); self._send(200, data, ctype, extra)

    def log_message(self, *a): pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); p = u.path
        if p in ("/", "/index.html", "/app-online.html"):
            f = STATIC / "app-online.html"
            return self._file(f if f.exists() else STATIC / "index.html", "text/html; charset=utf-8",
                              {"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})
        m = re.match(r"^/tiles/([a-z]+)/(\d+)/(\d+)/(\d+)\.(\w+)$", p)
        if m:
            laag, z, x, y, ext = m.groups(); src = TILE_SRC.get(laag)
            if not src: return self._send(404, b"", "text/plain")
            st, body, _ = http_get(src[0].format(z=z, x=x, y=y), headers={}, timeout=20)
            if st != 200: return self._send(502, b"", "text/plain")
            return self._send(200, body, src[1], {"Cache-Control": "public, max-age=86400"})
        if p == "/api/settings":
            return self._send(200, {"eigenaar_provider": RUNTIME.get("eigenaar_provider", ""),
                                    "eigenaar_base": RUNTIME.get("eigenaar_base", ""),
                                    "eigenaar_key_set": bool(RUNTIME.get("eigenaar_key")),
                                    "bag_key_set": bool(RUNTIME.get("bag_key")),
                                    "claude_key_set": bool(RUNTIME.get("claude_key")),
                                    "claude_model": RUNTIME.get("claude_model", "")})
        if p == "/api/kadaster/status":
            return self._send(200, {"eigenaar_api": bool(RUNTIME.get("eigenaar_provider")),
                                    "provider": RUNTIME.get("eigenaar_provider", "")})
        if p == "/api/comments":
            return self._send(200, _load_comments())
        if p == "/api/favorieten":
            return self._send(200, _load_favs())
        if p == "/api/afgekeurd":
            return self._send(200, _load_rejects())
        # provincie-datasets (lege bouwvlakken, on-demand geladen)
        mp = re.match(r"^/provincies/([a-z0-9\-]+\.(?:geojson|json))$", p)
        if mp:
            f = ROOT / "data" / "provincies" / mp.group(1)
            if f.is_file():
                return self._send(200, f.read_bytes(),
                                  "application/json; charset=utf-8",
                                  {"Cache-Control": "public, max-age=300",
                                   "Access-Control-Allow-Origin": "*"})
            return self._send(404, {"error": "provincie niet gevonden"})
        # overige statics (vendor etc.)
        safe = (STATIC / p.lstrip("/")).resolve()
        if str(safe).startswith(str(STATIC)) and safe.is_file():
            ct = "text/html" if safe.suffix==".html" else ("text/css" if safe.suffix==".css" else
                 ("application/javascript" if safe.suffix==".js" else "application/octet-stream"))
            return self._file(safe, ct)
        return self._send(404, b"not found", "text/plain")

    def _body(self):
        n = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(n) if n else b""

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        raw = self._body()
        if p == "/api/settings":
            try: d = json.loads(raw or b"{}")
            except Exception: d = {}
            for k, v in d.items():
                if v: RUNTIME[k] = v
            _save_settings()  # bewaar keys lokaal zodat ze een herstart overleven
            return self._send(200, {"ok": True, "bag_key_set": bool(RUNTIME.get("bag_key")),
                                    "claude_key_set": bool(RUNTIME.get("claude_key")),
                                    "eigenaar_provider": RUNTIME.get("eigenaar_provider", "")})
        if p == "/api/comments":
            try: d = json.loads(raw or b"{}")
            except Exception: return self._send(400, {"error": "bad json"})
            key = (d.get("key") or "").strip()
            if not key: return self._send(400, {"error": "geen key"})
            store = _load_comments()
            txt = (d.get("tekst") or "").strip()
            if txt:
                store[key] = {"tekst": txt, "adres": d.get("adres", ""),
                              "mode": d.get("mode", ""), "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
            else:
                store.pop(key, None)
            _save_comments(store)
            return self._send(200, {"ok": True, "n": len(store)})
        if p == "/api/favorieten":
            try: d = json.loads(raw or b"{}")
            except Exception: return self._send(400, {"error": "bad json"})
            key = (d.get("key") or "").strip()
            if not key: return self._send(400, {"error": "geen key"})
            store = _load_favs()
            if d.get("verwijder"):
                store.pop(key, None)
            else:
                fav = d.get("fav") or {}
                fav["ts"] = fav.get("ts") or time.strftime("%Y-%m-%dT%H:%M:%S")
                store[key] = fav
            _save_favs(store)
            return self._send(200, {"ok": True, "n": len(store)})
        if p == "/api/afgekeurd":
            try: d = json.loads(raw or b"{}")
            except Exception: return self._send(400, {"error": "bad json"})
            key = (d.get("key") or "").strip()
            if not key: return self._send(400, {"error": "geen key"})
            store = _load_rejects()
            if d.get("verwijder"):
                store.pop(key, None)
            else:
                rej = d.get("rej") or {}
                rej["ts"] = rej.get("ts") or time.strftime("%Y-%m-%dT%H:%M:%S")
                store[key] = rej
            _save_rejects(store)
            return self._send(200, {"ok": True, "n": len(store)})
        if p == "/api/ophalen":
            try: d = json.loads(raw or b"{}")
            except Exception: return self._send(400, {"error": "bad json"})
            try:
                return self._send(200, ophalen(float(d["lon"]), float(d["lat"]), d.get("adres")))
            except Exception as e:  # noqa
                return self._send(500, {"error": str(e)})
        if p == "/api/samenvatting":
            try: d = json.loads(raw or b"{}")
            except Exception: return self._send(400, {"error": "bad json"})
            try:
                return self._send(200, claude_samenvatting(d))
            except Exception as e:  # noqa
                return self._send(500, {"status": "fout", "toelichting": str(e)})
        if p == "/api/kadaster/pdf":
            if raw[:5] != b"%PDF-":
                return self._send(400, {"fout": "geen PDF"})
            tmp = None
            try:
                import tempfile as _t
                with _t.NamedTemporaryFile(suffix=".pdf", delete=False) as fh:
                    fh.write(raw); tmp = fh.name
                txt = _pdf_text(tmp)
                if not txt:
                    return self._send(200, {"fout": "Kon de PDF niet lezen. De app probeert zelf 'pypdf' te "
                                            "installeren — daarvoor is éénmalig internet nodig. Controleer je "
                                            "internetverbinding en probeer het nog eens; of gebruik de eigenaar-API (⚙️)."})
                return self._send(200, parse_eigendom(txt))
            finally:
                if tmp and os.path.exists(tmp): os.remove(tmp)
        return self._send(404, {"error": "unknown"})


def main():
    if not (STATIC / "app-online.html").exists():
        print("LET OP: web/static/app-online.html ontbreekt — draai dit script vanuit de projectmap.")
    _load_settings_into_runtime()  # bewaarde API-keys terugladen (lokaal, gitignored)
    if RUNTIME.get("claude_key"):
        print("  (Claude API-key geladen uit data/settings.local.json)")
    print(f"Vastgoedchecker draait op  http://localhost:{PORT}")
    print("Stoppen: sluit dit venster of druk Ctrl+C.")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
