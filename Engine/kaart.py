import atexit
import heapq
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
import copy
from collections import Counter, defaultdict
import webbrowser
import zlib
import zipfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests
try:
    import plan_import  # bestemmingsplannen (plan_import.py moet naast kaart.py staan)
except ImportError:
    plan_import = None

try:
    import drie_d  # 3D-gebouwen (drie_d.py moet naast kaart.py staan)
except ImportError:
    drie_d = None

try:
    import terrein  # 3D-terrein (terrein.py en drie_d.py moeten naast kaart.py staan)
except ImportError:
    terrein = None

try:
    import bomen  # bomen op de BGT-vegetatiepunten (bomen.py, met terrein.py en drie_d.py, naast kaart.py)
except ImportError:
    bomen = None

try:
    import lichtmasten  # lantaarnpalen uit de BGT als Lamp-element (lichtmasten.py naast kaart.py; gebruikt bomen.py voor de terreinhoogte)
except ImportError:
    lichtmasten = None

try:
    import groen  # bomen en heesters verdeeld over de groenvlakken (groen.py naast kaart.py; gebruikt bomen.py en stijl.py)
except ImportError:
    groen = None

try:
    import bouwdelen  # overige bouwdelen (overkappingen, luifels, ...) uit de BGT als morph (bouwdelen.py naast kaart.py)
except ImportError:
    bouwdelen = None

try:
    import stijl  # kleur per soort (functie, fysiek voorkomen, plus-fysiek voorkomen); stijl.py naast kaart.py
except ImportError:
    stijl = None

SERVER_POORT = 8765
RD = "http://www.opengis.net/def/crs/EPSG/0/28992"
MAX_ZIJDE = 3000  # meter: de grootste zijde van een importgebied; grotere gebieden worden in blokken verwerkt
BLOK_2D = 500  # meter: zo groot zijn de blokken voor de 2D-lagen
MAX_PAGINAS = 200  # pagina's van 1000 objecten per laag; daarna melden we dat het is afgekapt
GEOREFERENTIE = "rd"  # "rd": RD-coördinaten rechtstreeks; "lokaal": midden van het gebied op (0,0)
MAPNAAM = "PDOK Import"  # map in de laaginstellingen waarin nieuwe lagen komen

# Een bestemmingsplan (gml of zip met gml) kies je in het kaartvenster. De browser stuurt het
# bestand naar dit programma, dat het tijdelijk bewaart in een eigen map. Die map wordt
# opgeruimd als je het programma afsluit.
MAX_PLAN_MB = 300
UPLOAD_MAP = tempfile.mkdtemp(prefix="pdok_archicad_")
atexit.register(lambda: shutil.rmtree(UPLOAD_MAP, ignore_errors=True))
PLANNEN = {}  # token -> {"pad": pad naar de gml, "naam": oorspronkelijke bestandsnaam}

BRONNEN = {
    "bgt": {
        "naam": "BGT",
        "basis": "https://api.pdok.nl/lv/bgt/ogc/v1",
        "voorvoegsel": "BGT_",
    },
    "kad": {
        "naam": "Kadaster",
        "basis": "https://api.pdok.nl/kadaster/brk-kadastrale-kaart/ogc/v1",
        "voorvoegsel": "KAD_",
    },
}
KAD_STANDAARD_AAN = {"perceel"}
KAD_UITGESLOTEN = {"nummeraanduidingreeks", "openbareruimtenaam", "kadastralegrens"}

# Standaard pen per laag (in het kaartvenster per import aan te passen).
# Bij lijnen is dit de lijnpen, bij vlakken de randpen. Lagen die hier niet staan
# krijgen de standaardpen.
STANDAARD_PENNEN = {"kad:perceel": 3, "kad:bebouwing": 43}
BGT_STANDAARDPEN = 1  # pen voor alle BGT-lagen, tenzij je in het venster iets anders invult

# Perceelnummers als tekst (bij Kadaster: Perceel). In het formaat mag je {sectie},
# {perceelnummer} en {gemeente} gebruiken, bijvoorbeeld "{perceelnummer}" voor alleen het nummer.
PERCEELTEKST_FORMAAT = "{sectie} {perceelnummer}"
PERCEELTEKST_HOOGTE = 2.5  # hoogte van de tekst, zoals CreateTexts die verwacht
PERCEELTEKSTPEN = 3        # pen van de tekst, als je in het venster geen pen voor de percelen kiest
PERCEELTEKSTLAAG = "KAD_perceelnummer"
STRAATNAAM_HOOGTE = 3.5     # hoogte van de straatnaamteksten
STRAATNAAM_PEN = 1          # vaste pen
STRAATNAAMLAAG = "BGT_straatnamen"

# Lagen die we niet aanbieden: historisch (leeg sinds 2020) en alleen labels
UITGESLOTEN = {
    "ongeclassificeerdobject", "overigescheiding",
    "openbareruimtelabel", "pand_nummeraanduiding",
}
# Bruggen en tunnels liggen per definitie niet op maaiveld
ALTIJD_ALLE_NIVEAUS = {"overbruggingsdeel", "tunneldeel"}
STANDAARD_AAN = {"pand", "wegdeel", "waterdeel"}
PUNT_STRAAL = 0.2  # meter, grootte van het symbool voor puntobjecten
CONTOURPEN = 1  # randpen van vlakken als er in het venster geen pen is gekozen

# Vulkleur (rood, groen, blauw van 0-255) per BGT-laag met vlakken.
# Lagen die hier niet staan houden de standaardkleur van Archicad.
KLEUREN = {
    "pand": (232, 232, 236),               # lichtgrijs, lichter dan de wegdelen
    "gebouwinstallatie": (218, 218, 224),
    "overigbouwwerk": (224, 224, 230),
    "wegdeel": (200, 200, 200),
    "ondersteunendwegdeel": (170, 175, 150),
    "weginrichtingselement_vlak": (240, 200, 100),
    "onbegroeidterreindeel": (226, 212, 175),
    "begroeidterreindeel": (165, 210, 140),
    "vegetatieobject_vlak": (110, 170, 100),
    "waterdeel": (140, 190, 235),
    "ondersteunendwaterdeel": (175, 210, 235),
    "scheiding_vlak": (120, 120, 120),
    "kunstwerkdeel_vlak": (160, 140, 175),
    "overbruggingsdeel": (150, 150, 175),
    "tunneldeel": (130, 130, 130),
    "functioneelgebied": (235, 228, 190),
}

# Terugvaller als er geen effen vulling wordt gevonden. Dit is de vulling uit jouw
# project; in een ander project moet dit een eigen effen vulling zijn.
STANDAARD_EFFEN_VULLING = {"guid": "15EA2209-88BC-4272-8954-87ECD199FFD9"}


# ---------------------------------------------------------------- Archicad

_POORT = {"n": None}
TIJDSLIMIET = (10, 900)   # seconden: (verbinden, wachten op een antwoord van Archicad)


VERSIE = "onbekend"      # de motor zet dit uit versie.txt
NAMESPACE = "PDOKImport"   # de opdrachten van de add-on zelf (niet meer van Tapir)

# Wat de add-on al kan. Wat nog niet beschikbaar is, wordt in de pagina uitgeschakeld en overgeslagen.
BESCHIKBAAR = {"tekst": True, "gebouwen": True, "terrein": True, "bomen": True, "lichtmasten": True, "bouwdelen": True, "groen": True}
ADDON = True          # de motor draait in de add-on: de terreincode slaat de controles over die voor Tapir waren
SKIRT_BEKEND = True   # de add-on zet skirtLevel rechtstreeks: een diepte onder het referentievlak (level)


# ---------------------------------------------------------------- projectlocatie (Survey Point)
#
# De import werkt in RD (het landelijke stelsel). In Archicad is het Survey Point het nulpunt van dat stelsel: de omrekening van
# projectcoordinaten naar het Survey Point-stelsel (zijn plek in het project en de Project North-draaiing) is een 3x4-matrix
# (GetSurveyPointTransformation). Met die matrix en haar inverse rekenen we RD om naar het project, en bij het teruglezen weer terug.
# Staat het Survey Point op het projectnulpunt (de nulwaarden), dan is de matrix de eenheidsmatrix en gebeurt er niets: het
# projectnulpunt is dan RD (0, 0).
PROJECT = {"actief": False, "tekst": "De projectlocatie is nog niet gelezen.", "waarschuwing": ""}
_T = None        # None: geen omrekening nodig; anders {"m": projectToSurvey, "i": surveyToProject}, elk 12 getallen (3x4, rij voor rij)
EENHEID = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0]


def _inverteer(m):
    """De inverse van een 3x4-matrix (een 3x3 deel plus een verschuiving), of None als hij niet te inverteren is."""
    a, b, c, tx, d, e, f, ty, g, h, i, tz = m
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return None
    r = [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det,
         (f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det,
         (d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]
    return [r[0], r[1], r[2], -(r[0] * tx + r[1] * ty + r[2] * tz),
            r[3], r[4], r[5], -(r[3] * tx + r[4] * ty + r[5] * tz),
            r[6], r[7], r[8], -(r[6] * tx + r[7] * ty + r[8] * tz)]


VIRTUEEL = None     # (x, y): de verschuiving van het virtuele nulpunt van Archicad (None: niet gelezen)


def verschuiving_matrices(ox, oy):
    """API-coordinaten = wereldcoordinaten min de verschuiving (de API meet vanaf het virtuele nulpunt, dat op (ox, oy) ligt)."""
    m = [1.0, 0.0, 0.0, ox, 0.0, 1.0, 0.0, oy, 0.0, 0.0, 1.0, 0.0]          # API -> wereld
    i = [1.0, 0.0, 0.0, -ox, 0.0, 1.0, 0.0, -oy, 0.0, 0.0, 1.0, 0.0]        # wereld -> API
    return m, i


def lees_virtueel_nulpunt():
    """Leest de verschuiving van het virtuele nulpunt (alleen in een 2D-venster; we wisselen zo nodig tijdelijk naar de plattegrond)."""
    global VIRTUEEL
    VIRTUEEL = None
    try:
        with PlattegrondActief():
            o = _tapir_ruw("GetProjectOffset")
        d = pak(o) if o.get("succeeded", True) else {}
        if "offsetX" in d and "offsetY" in d:
            VIRTUEEL = (float(d["offsetX"]), float(d["offsetY"]))
            print(f"Virtueel nulpunt van Archicad: verschuiving x {VIRTUEEL[0]:.4f}, y {VIRTUEEL[1]:.4f} m "
                  f"(alle API-coordinaten worden vanaf dit punt gemeten)")
        else:
            print("LET OP: het virtuele nulpunt van Archicad kon niet worden gelezen: "
                  + str((o.get("error") or {}).get("message", o)) + ". Zet de plattegrond actief; zonder dit kunnen objecten verschoven komen.")
    except Exception as fout:
        print(f"LET OP: het virtuele nulpunt van Archicad kon niet worden gelezen ({fout}).")
    return VIRTUEEL


PROJECTLOCATIE_GEBRUIKEN = True     # het Survey Point wordt gelezen; staat het op de eenheidsmatrix (0, 0, 0) dan verandert er niets


def _samenstel(a, b):
    """De 3x4-matrix die eerst b en dan a toepast (rij voor rij)."""
    ra = [a[0:3], a[4:7], a[8:11]]
    rb = [b[0:3], b[4:7], b[8:11]]
    ta, tb = (a[3], a[7], a[11]), (b[3], b[7], b[11])
    r = [[sum(ra[i][k] * rb[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    t = [sum(ra[i][k] * tb[k] for k in range(3)) + ta[i] for i in range(3)]
    return [r[0][0], r[0][1], r[0][2], t[0], r[1][0], r[1][1], r[1][2], t[1], r[2][0], r[2][1], r[2][2], t[2]]


def _zet_omrekening(survey_m=None, survey_i=None):
    """Bepaalt _T uit het Survey Point (RD <-> projectcoordinaten van het absolute projectnulpunt) en de verschuiving van het virtuele
    nulpunt (projectcoordinaten <-> de coordinaten van de API). De volgorde: RD -> project (Survey Point) -> API (min de verschuiving)."""
    global _T
    ox, oy = VIRTUEEL if VIRTUEEL else (0.0, 0.0)
    verschoven = abs(ox) > 1e-6 or abs(oy) > 1e-6
    if survey_m is None and not verschoven:
        _T = None
        return
    mo, io = verschuiving_matrices(ox, oy)                    # API -> project, project -> API
    if survey_m is None:
        _T = {"m": mo, "i": io}
    else:
        _T = {"m": _samenstel(survey_m, mo), "i": _samenstel(io, survey_i)}


def laad_projectlocatie():
    """Leest de omrekening van het Survey Point en bepaalt de omrekening RD <-> API-coordinaten (met de verschuiving van het virtuele
    nulpunt). Geeft PROJECT terug (tekst en waarschuwing)."""
    global _T
    _T = None
    PROJECT.update(actief=False, waarschuwing="")
    verschuiving = ""
    if VIRTUEEL and (abs(VIRTUEEL[0]) > 1e-6 or abs(VIRTUEEL[1]) > 1e-6):
        verschuiving = (f" Het virtuele nulpunt van Archicad ligt op ({VIRTUEEL[0]:.2f}, {VIRTUEEL[1]:.2f}); "
                        f"alle coordinaten worden daarvoor gecorrigeerd.")
    if not PROJECTLOCATIE_GEBRUIKEN:
        PROJECT["tekst"] = "De projectlocatie (Survey Point) wordt niet gebruikt: het projectnulpunt wordt als RD (0, 0) gezien." + verschuiving
        _zet_omrekening()
        return PROJECT
    m = None
    try:
        r = _tapir_ruw("GetSurveyPointTransformation")
        lijst = pak(r).get("projectToSurvey") if r.get("succeeded") else None
        if lijst and len(lijst) == 12:
            m = [float(w) for w in lijst]
    except Exception as fout:
        PROJECT["tekst"] = f"De projectlocatie kon niet worden gelezen ({fout}); het projectnulpunt wordt als RD (0, 0) gezien." + verschuiving
        _zet_omrekening()
        return PROJECT
    if m is None:
        PROJECT["tekst"] = "De projectlocatie (Survey Point) kon niet worden gelezen; het projectnulpunt wordt als RD (0, 0) gezien." + verschuiving
        _zet_omrekening()
        return PROJECT
    inverse = _inverteer(m)
    if inverse is None:
        PROJECT.update(tekst="De omrekening van het Survey Point is niet te inverteren; het projectnulpunt wordt als RD (0, 0) gezien." + verschuiving,
                       waarschuwing="De omrekening van het Survey Point is niet bruikbaar (Location Settings > Survey Point).")
        _zet_omrekening()
        return PROJECT
    if all(abs(w - v) < 1e-9 for w, v in zip(m, EENHEID)):
        PROJECT.update(actief=False, tekst="Het Survey Point staat op het projectnulpunt (0, 0, 0): het projectnulpunt wordt als RD (0, 0) gezien." + verschuiving)
        _zet_omrekening()
        return PROJECT
    _zet_omrekening(m, inverse)
    e, n, h = m[3], m[7], m[11]                     # het projectnulpunt in het Survey Point-stelsel (RD)
    draai = math.degrees(math.atan2(m[4], m[0]))
    schaal = math.hypot(m[0], m[4])
    waarschuwing = ""
    if not (-10000 <= e <= 320000 and 280000 <= n <= 630000):
        waarschuwing = (f"Het projectnulpunt ligt volgens het Survey Point op ({e:.1f}, {n:.1f}), buiten het bereik van RD New. "
                        f"Easting en Northing van het Survey Point (Opties > Projectvoorkeuren > Locatie-instellingen) zijn de plek van het "
                        f"Survey Point ten opzichte van het projectnulpunt, in de lengte-eenheid van je project. Het Survey Point is RD (0, 0), "
                        f"dus Easting en Northing zijn MIN de RD-coordinaten van het projectnulpunt.")
    PROJECT.update(actief=True, waarschuwing=waarschuwing,
                   tekst=(f"Volgens het Survey Point ligt het projectnulpunt op RD ({e:.2f}, {n:.2f}), hoogte {h:.2f} m"
                          + (f"; het project is {draai:.2f} graden gedraaid" if abs(draai) > 1e-6 else "")
                          + (f"; schaal {schaal:g}" if abs(schaal - 1) > 1e-9 else "")
                          + ". Alle coordinaten worden omgerekend van RD naar het project." + verschuiving))
    return PROJECT


def _pas_toe(m, x, y, z=None):
    return (m[0] * x + m[1] * y + (m[2] * z if z is not None else 0.0) + m[3],
            m[4] * x + m[5] * y + (m[6] * z if z is not None else 0.0) + m[7],
            None if z is None else m[8] * x + m[9] * y + m[10] * z + m[11])


def naar_project(x, y, z=None):
    """RD -> projectcoordinaten (x, y, z); z blijft None als hij niet is opgegeven."""
    return (x, y, z) if _T is None else _pas_toe(_T["i"], x, y, z)


def naar_rd(x, y, z=None):
    """Projectcoordinaten -> RD."""
    return (x, y, z) if _T is None else _pas_toe(_T["m"], x, y, z)


def _dz():
    """De verschuiving in hoogte van RD naar het project (z_project = z_RD + dz)."""
    return _T["i"][11]


def _hoek_naar_project(hoek):
    """Een hoek (radialen) in RD wordt in het project: min de draaiing van het project ten opzichte van RD."""
    return hoek - math.atan2(_T["m"][4], _T["m"][0])


def _punt_p(c, met_z=False):
    c["x"], c["y"], z = naar_project(c["x"], c["y"], c.get("z") if met_z else None)
    if met_z and z is not None:
        c["z"] = z


def _p_polylijnen(par):
    for it in par.get("polylinesData", []):
        for c in it.get("coordinates", []):
            _punt_p(c)


def _p_vlakken(par):
    for it in par.get("hatchesData", []):
        for c in it.get("coordinates", []):
            _punt_p(c)
        for g in it.get("holes", []):
            for c in g.get("polygonOutline") or g.get("polygonCoordinates") or []:
                _punt_p(c)


def _p_teksten(par):
    for it in par.get("textsData", []):
        if "coordinate" in it:
            _punt_p(it["coordinate"])
        if "angle" in it:
            it["angle"] = _hoek_naar_project(it["angle"])


def _p_meshes(par):
    dz = _dz()
    for it in par.get("meshesData", []):
        for c in it.get("polygonCoordinates", []):
            _punt_p(c, True)
        for g in it.get("holes", []):
            for c in g.get("polygonCoordinates", []):
                _punt_p(c, True)
        for sl in it.get("sublines", []):
            for c in sl.get("coordinates", []):
                _punt_p(c, True)
        if "skirtLevel" in it:
            it["skirtLevel"] = round(it["skirtLevel"] - dz, 6)        # onderkant = level - skirtLevel, en de onderkant verschuift mee


def _p_morphs(par):
    for it in par.get("morphsData", []):
        if "basePoint" in it:
            _punt_p(it["basePoint"], True)
        i = _T["i"]
        if any(abs(w - v) > 1e-12 for w, v in zip((i[0], i[1], i[4], i[5]), (1.0, 0.0, 0.0, 1.0))):    # het lichaam draait mee
            for v in (it.get("body") or {}).get("vertices", []):
                x, y = v["x"], v["y"]
                v["x"] = i[0] * x + i[1] * y
                v["y"] = i[4] * x + i[5] * y


def _p_objecten(par):
    for it in par.get("objectsData", []):
        if "coordinates" in it:
            _punt_p(it["coordinates"], True)
        if "angle" in it:
            it["angle"] = _hoek_naar_project(it["angle"])


def _p_lampen(par):
    for it in par.get("lampsData", []):
        if "coordinates" in it:
            _punt_p(it["coordinates"], True)
        if "angle" in it:
            it["angle"] = _hoek_naar_project(it["angle"])


_NAAR_PROJECT = {"CreateLamps": _p_lampen, "CreatePolylines": _p_polylijnen, "CreateHatches": _p_vlakken, "CreateTexts": _p_teksten,
                 "CreateMeshes": _p_meshes, "CreateMorphs": _p_morphs, "CreateObjects": _p_objecten}


def _details_naar_rd(antwoord):
    """Zet de omtrek van gelezen meshes terug naar RD."""
    dz = _dz()
    for it in pak(antwoord).get("detailsOfElements", []):
        d = it.get("details") or {}
        for c in d.get("polygonCoordinates", []):
            c["x"], c["y"], c["z"] = naar_rd(c["x"], c["y"], c["z"])
        for g in d.get("holes", []):
            for c in g.get("polygonCoordinates", []):
                c["x"], c["y"], c["z"] = naar_rd(c["x"], c["y"], c["z"])
        if "skirtLevel" in d:
            d["skirtLevel"] = d["skirtLevel"] + dz


def tapir(naam, parameters=None):
    """Roept een opdracht van de add-on aan (de naam is een erfenis uit de tijd van Tapir). Coordinaten die wij sturen zijn RD;
    ze worden hier omgerekend naar het project, en teruggelezen meshes weer naar RD."""
    if _T is not None and parameters and naam in _NAAR_PROJECT:
        parameters = copy.deepcopy(parameters)
        _NAAR_PROJECT[naam](parameters)
    antwoord = _tapir_ruw(naam, parameters)
    if _T is not None and naam == "GetDetailsOfElements" and antwoord.get("succeeded", True):
        _details_naar_rd(antwoord)
    if _T is not None and naam == "GetMeshSurfaces" and antwoord.get("succeeded", True):
        for opp in pak(antwoord).get("surfaces", []):
            v = opp.get("vertices") or []
            for i in range(0, len(v) - 2, 3):
                v[i], v[i + 1], v[i + 2] = naar_rd(v[i], v[i + 1], v[i + 2])
    return antwoord


# ---------------------------------------------------------------- de bibliotheek (voor het zoekvak bij de bomen)
BIBLIOTHEEK = {"namen": None, "klein": None, "fout": "", "slot": threading.Lock()}


def bibliotheek_namen(vernieuw=False):
    """De namen van alle plaatsbare bibliotheekobjecten. Wordt een keer opgehaald (dat duurt even bij een grote bibliotheek) en bewaard.
    Geeft None als de add-on de bibliotheek niet kan lezen (bijvoorbeeld een oudere versie)."""
    with BIBLIOTHEEK["slot"]:
        if BIBLIOTHEEK["namen"] is None or vernieuw:
            try:
                r = _tapir_ruw("GetLibraryObjectNames")
                lijst = pak(r).get("names") if r.get("succeeded") else None
                if lijst is None:
                    raise RuntimeError(str(r.get("error", r))[:200])
                BIBLIOTHEEK["namen"] = sorted(set(str(n) for n in lijst), key=str.casefold)
                BIBLIOTHEEK["klein"] = {n.casefold(): n for n in BIBLIOTHEEK["namen"]}
                BIBLIOTHEEK["fout"] = ""
            except Exception as fout:
                BIBLIOTHEEK["namen"] = None
                BIBLIOTHEEK["klein"] = None
                BIBLIOTHEEK["fout"] = str(fout)
        return BIBLIOTHEEK["namen"]


def zoek_bibliotheek(vraag, limiet=15, vernieuw=False):
    """Zoekt in de bibliotheek: alle woorden van de vraag moeten in de naam voorkomen; namen die ermee beginnen komen eerst."""
    namen = bibliotheek_namen(vernieuw)
    if namen is None:
        return {"beschikbaar": False, "fout": BIBLIOTHEEK["fout"]}
    q = (vraag or "").strip().casefold()
    woorden = q.split()
    treffers = []
    if woorden:
        begin, bevat = [], []
        for n in namen:
            k = n.casefold()
            if all(w in k for w in woorden):
                (begin if k.startswith(woorden[0]) else bevat).append(n)
        treffers = begin + bevat
    exact = BIBLIOTHEEK["klein"].get(q)
    return {"beschikbaar": True, "aantal_totaal": len(namen), "aantal": len(treffers), "resultaten": treffers[:limiet],
            "exact": bool(exact), "exacte_naam": exact or ""}


# ---------------------------------------------------------------- een nieuwe versie? (github.com, de releasepagina van de add-on)
UPDATE_REPO = "IngeniumBT/PDOK"
UPDATE = {"nieuwe": None, "gecontroleerd": False, "fout": ""}


def _versie_tuple(tekst):
    return tuple(int(x) for x in re.findall(r"\d+", str(tekst))[:3])


def controleer_update(huidig, timeout=6):
    """Vraagt aan GitHub wat de nieuwste release is en bewaart in UPDATE of die nieuwer is dan de draaiende versie. Er worden geen gegevens
    van de gebruiker verstuurd; stilzwijgend als het niet lukt (geen internet, of een repository die niet openbaar is)."""
    UPDATE.update(gecontroleerd=True, nieuwe=None, fout="")
    try:
        r = requests.get(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest", timeout=timeout,
                         headers={"Accept": "application/vnd.github+json", "User-Agent": "PDOKImport"})
        if r.status_code != 200:
            UPDATE["fout"] = f"HTTP {r.status_code}"
            return None
        d = r.json()
        tag = str(d.get("tag_name") or "")
        if _versie_tuple(huidig) and _versie_tuple(tag) > _versie_tuple(huidig):
            UPDATE["nieuwe"] = {"versie": tag.lstrip("vV"), "url": d.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases", "naam": d.get("name") or tag}
    except Exception as fout:
        UPDATE["fout"] = str(fout)[:200]
    return UPDATE["nieuwe"]


def toegestane_url(url):
    """Alleen de releasepagina van de add-on mag vanuit het palet in de browser worden geopend."""
    return str(url).startswith(f"https://github.com/{UPDATE_REPO}/")


def _instelling_ids(html):
    """De id's van alle invoervelden in de pagina (behalve het zoekveld en de bestandskiezer): die worden onthouden."""
    ids = []
    for tag in re.findall(r"<(?:input|select)\b[^>]*>", html.split("<script>")[0]):
        m = re.search(r'\sid="([^"]+)"', tag)
        if m and 'type="file"' not in tag and m.group(1) not in ("adres",):
            ids.append(m.group(1))
    return ids


# ---------------------------------------------------------------- Soorten meten (welke BGT-eigenschappen komen voor?)
def _eigenschap(eig, *namen):
    for n in namen:
        w = eig.get(n)
        if w not in (None, ""):
            return str(w).strip()
    return "(leeg)"


def _ring_oppervlak(ring):
    return abs(sum(ring[i][0] * ring[(i + 1) % len(ring)][1] - ring[(i + 1) % len(ring)][0] * ring[i][1] for i in range(len(ring)))) / 2


def _geo_oppervlak(geo):
    """Oppervlak (m2) van een Polygon of MultiPolygon in RD; 0 voor andere geometrieen."""
    if not geo:
        return 0.0
    soort, c = geo.get("type"), geo.get("coordinates")
    polygonen = [c] if soort == "Polygon" else (c if soort == "MultiPolygon" else [])
    return sum(_ring_oppervlak(p[0]) - sum(_ring_oppervlak(g) for g in p[1:]) for p in polygonen if p and p[0])


def soorten_in_gebied(gebied):
    """Meet voor het gebied welke combinaties van BGT-eigenschappen (functie, fysiek voorkomen, plus-fysiek voorkomen) er voorkomen, in de 2D-bron
    (de BGT-lagen bij PDOK) en in de 3D-bron (de terreintegels), met aantallen en oppervlakte. Er wordt niets veranderd."""
    x_min, y_min, x_max, y_max = gebied
    print(f"Soorten in het gebied x {x_min:.0f} tot {x_max:.0f}, y {y_min:.0f} tot {y_max:.0f}\n")
    print("=== 2D: de BGT-lagen bij PDOK ===")
    totaal_n, totaal_opp = 0, 0.0
    for laag in sorted(KLEUREN):
        try:
            features = haal_features("bgt", laag, x_min, y_min, x_max, y_max)
        except Exception as fout:
            print(f"{laag}: ophalen mislukt ({fout})")
            continue
        combos = defaultdict(lambda: [0, 0.0])
        andere_niveaus = 0
        for f in features:
            eig = f.get("properties") or {}
            geo = f.get("geometry") or {}
            if eig.get("eind_registratie") or geo.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            if (eig.get("relatieve_hoogteligging") or 0) != 0:
                andere_niveaus += 1
                continue
            sleutel = (_eigenschap(eig, "functie", "bgt_functie"), _eigenschap(eig, "fysiek_voorkomen", "bgt_fysiekvoorkomen"),
                       _eigenschap(eig, "plus_fysiek_voorkomen", "plus_fysiekvoorkomen"))
            combos[sleutel][0] += 1
            combos[sleutel][1] += _geo_oppervlak(geo)
        if not combos and not andere_niveaus:
            continue
        n = sum(v[0] for v in combos.values())
        opp = sum(v[1] for v in combos.values())
        totaal_n += n
        totaal_opp += opp
        print(f"\n{laag}: {n} vlakken, {opp:.0f} m2, {len(combos)} combinaties" + (f" (daarnaast {andere_niveaus} objecten boven of onder maaiveld, die niet worden meegeteld)" if andere_niveaus else ""))
        for (functie, fysiek, plus), (nn, oo) in sorted(combos.items(), key=lambda x: -x[1][1])[:15]:
            print(f"   {functie} | {fysiek} | {plus}: {nn}, {oo:.0f} m2")
        if len(combos) > 15:
            print(f"   ... en nog {len(combos) - 15} kleinere combinaties")
    print(f"\nTotaal 2D: {totaal_n} vlakken, {totaal_opp:.0f} m2.")
    print("\n=== 3D: de terreintegels (3D Basisvoorziening) ===")
    if terrein is None:
        print("terrein.py ontbreekt; de 3D-bron kan niet worden bekeken.")
        return 0
    try:
        terrein.soorten_3d((x_min, y_min, x_max, y_max))
    except Exception as fout:
        print(f"De 3D-bron kon niet worden gelezen: {fout}")
    return 0


def zet_archicad_poort(poort):
    """De poort van Archicads JSON-interface; de add-on geeft die door aan de motor."""
    _POORT["n"] = int(poort)


def archicad_poort():
    if _POORT["n"] is None:
        _POORT["n"] = 19723                       # de standaardpoort van Archicad
    return _POORT["n"]


def _post(json_inhoud, naam):
    """Stuurt een aanvraag naar Archicad, met een tijdslimiet en een tweede poging als de verbinding weg is."""
    for poging in (1, 2):
        try:
            return requests.post(f"http://127.0.0.1:{archicad_poort()}", json=json_inhoud, timeout=TIJDSLIMIET).json()
        except requests.exceptions.ReadTimeout:
            raise RuntimeError(
                f"Archicad antwoordt niet binnen {TIJDSLIMIET[1] // 60} minuten op '{naam}'. Is Archicad bezig, of "
                f"wacht er een venster of dialoog in Archicad op een antwoord? Sluit die en probeer het opnieuw.")
        except requests.exceptions.ConnectionError:
            if poging == 2:
                raise RuntimeError("Geen verbinding met Archicad. Staat Archicad nog open?")


def _tapir_ruw(naam, parameters=None):
    """Roept een opdracht van de add-on aan, zonder coordinaten om te rekenen."""
    return _post({
        "command": "API.ExecuteAddOnCommand",
        "parameters": {
            "addOnCommandId": {"commandNamespace": NAMESPACE, "commandName": naam},
            "addOnCommandParameters": parameters or {},
        },
    }, naam)


def pak(antwoord):
    return antwoord.get("result", {}).get("addOnCommandResponse", {})


def officieel(commando, parameters=None):
    return _post({"command": commando, "parameters": parameters or {}}, commando)


def alle_lagen():
    lagen = pak(tapir("GetLayers")).get("layers", [])
    return {laag["name"]: laag for laag in lagen}


def zorg_voor_laag(naam):
    """Geeft het laagnummer. Een nieuwe laag wordt in de map MAPNAAM gezet."""
    r = tapir("EnsureLayer", {"name": naam, "folder": [MAPNAAM]})
    if not r.get("succeeded") or "index" not in pak(r):
        raise RuntimeError(f"De laag {naam} kon niet worden aangemaakt: {str(r.get('error', r))[:300]}")
    return pak(r)["index"]


def zoek_volle_vulling():
    """Zoekt een effen vulling in het project, zodat de kleur zichtbaar is."""
    try:
        lijst = officieel("API.GetAttributesByType", {"attributeType": "Fill"})
        ids = lijst.get("result", {}).get("attributeIds", [])
        d = officieel("API.GetFillAttributes", {"attributeIds": ids})
        attributen = [a.get("fillAttribute", a)
                      for a in d.get("result", {}).get("attributes", [])]
        for fa in attributen:
            if str(fa.get("subType", "")).lower().startswith("solid"):
                return fa["attributeId"]
        for fa in attributen:
            if "solid" in json.dumps(fa).lower():
                return fa["attributeId"]
    except Exception as fout:
        print("Effen vulling zoeken mislukt:", fout)
    return None


# -------------------------------------------------------------------- PDOK

def haal_lagenlijst():
    lijst = []
    for bron, cfg in BRONNEN.items():
        try:
            r = requests.get(f"{cfg['basis']}/collections",
                             params={"f": "json"}, timeout=60)
            r.raise_for_status()
            collecties = r.json()["collections"]
        except Exception as fout:
            print(f"Lagenlijst van {cfg['naam']} ophalen mislukt: {fout}")
            continue
        deel = []
        for c in collecties:
            if bron == "bgt" and c["id"] in UITGESLOTEN:
                continue
            if bron == "kad" and c["id"] in KAD_UITGESLOTEN:
                continue
            sleutel = f"{bron}:{c['id']}"
            aan = ((bron == "bgt" and c["id"] in STANDAARD_AAN)
                   or (bron == "kad" and c["id"] in KAD_STANDAARD_AAN))
            deel.append({
                "id": sleutel,
                "bron": bron,
                "bronnaam": cfg["naam"],
                "naam": c.get("title", c["id"]),
                "title": f"{cfg['naam']}: {c.get('title', c['id'])}",
                "aan": aan,
                "pen": STANDAARD_PENNEN.get(sleutel, BGT_STANDAARDPEN if bron == "bgt" else None),
            })
        deel.sort(key=lambda l: l["title"].lower())
        lijst += deel
    return lijst


def controleer_rd(features, bron, laag):
    """Stopt als de coordinaten er niet uitzien als RD (meters) maar als graden."""
    for feature in features[:1]:
        geo = feature.get("geometry")
        if not geo:
            continue
        c = geo["coordinates"]
        while isinstance(c, list) and c and isinstance(c[0], list):
            c = c[0]
        if isinstance(c, list) and c and abs(c[0]) < 1000:
            raise ValueError(
                f"{bron}:{laag} levert geen RD-coordinaten ({c[:2]}), laag overgeslagen")


def haal_features(bron, laag, x_min, y_min, x_max, y_max):
    url = f"{BRONNEN[bron]['basis']}/collections/{laag}/items"
    params = {
        "f": "json",
        "limit": 1000,
        "bbox": f"{x_min},{y_min},{x_max},{y_max}",
        "bbox-crs": RD,
        "crs": RD,
    }
    features = []
    afgekapt = True
    for _ in range(MAX_PAGINAS):
        r = requests.get(url, params=params, timeout=60)
        if r.status_code == 400 and params and params.get("limit") == 1000:
            params["limit"] = 100  # sommige API's staan minder per pagina toe
            r = requests.get(url, params=params, timeout=60)
        r.raise_for_status()
        data = r.json()
        features += data["features"]
        volgende = next(
            (l["href"] for l in data.get("links", []) if l.get("rel") == "next"),
            None,
        )
        if not volgende:
            afgekapt = False
            break
        url, params = volgende, None
    if afgekapt:
        print(f"   LET OP: {bron}:{laag} is afgekapt na {len(features)} objecten ({MAX_PAGINAS} pagina's); "
              f"kies een kleiner gebied, anders ontbreekt er iets.")
    controleer_rd(features, bron, laag)
    return features


# ---------------------------------------------------------------- Geometrie

def schoon(coords, midden_x, midden_y):
    """Trek het midden af en verwijder punten die (bijna) op elkaar liggen."""
    punten = []
    for p in coords:
        x, y = p[0] - midden_x, p[1] - midden_y
        if punten and abs(x - punten[-1]["x"]) < 0.001 and abs(y - punten[-1]["y"]) < 0.001:
            continue
        punten.append({"x": x, "y": y})
    return punten


def schoon_vlak(ring, midden_x, midden_y):
    """Ring voor een vulling: Archicad wil GEEN herhaald eindpunt."""
    punten = schoon(ring, midden_x, midden_y)
    while (len(punten) > 1
           and abs(punten[0]["x"] - punten[-1]["x"]) < 0.001
           and abs(punten[0]["y"] - punten[-1]["y"]) < 0.001):
        punten.pop()
    return punten


def oppervlak(punten):
    som = 0.0
    for k in range(len(punten)):
        a = punten[k]
        b = punten[(k + 1) % len(punten)]
        som += a["x"] * b["y"] - b["x"] * a["y"]
    return abs(som) / 2


def punt_symbool(coord, midden_x, midden_y):
    x, y = coord[0] - midden_x, coord[1] - midden_y
    punten = [
        {"x": x + PUNT_STRAAL * math.cos(k * math.pi / 4),
         "y": y + PUNT_STRAAL * math.sin(k * math.pi / 4)}
        for k in range(8)
    ]
    punten.append(dict(punten[0]))
    return punten


def maak_elementen(features, midden_x, midden_y, alle_niveaus, id_voorvoegsel=None):
    """Geeft (vlakken, lijnen): vlakken worden vullingen, de rest polylijnen. Met id_voorvoegsel krijgt elk vlak een Element-ID
    (voorvoegsel + id van het object, bij meer delen met -2, -3, ...)."""
    vlakken = []
    lijnen = []
    huidig = {"id": None, "n": 0}

    def voeg_vlak_toe(polygoon, stijl_eig=None):
        buiten = schoon_vlak(polygoon[0], midden_x, midden_y)
        if len(buiten) < 3 or oppervlak(buiten) < 0.0001:
            return
        gaten = []
        for ring in polygoon[1:]:
            gat = schoon_vlak(ring, midden_x, midden_y)
            if len(gat) >= 3 and oppervlak(gat) >= 0.0001:
                gaten.append({"polygonOutline": gat})
        element = {"floorInd": 0, "coordinates": buiten, "arcs": []}
        if huidig["id"]:
            huidig["n"] += 1
            element["id"] = huidig["id"] if huidig["n"] == 1 else f"{huidig['id']}-{huidig['n']}"
        if stijl_eig is not None:
            element["_eig"] = stijl_eig                  # alleen voor de kleur; wordt verwijderd voordat het naar Archicad gaat
        if gaten:
            element["holes"] = gaten
        vlakken.append(element)

    def voeg_lijn_toe(punten, minimum):
        if len(punten) >= minimum:
            lijnen.append({"floorInd": 0, "coordinates": punten, "arcs": []})

    for feature in features:
        eig = feature.get("properties") or {}
        if eig.get("eind_registratie"):
            continue
        if not alle_niveaus and (eig.get("relatieve_hoogteligging") or 0) != 0:
            continue
        geo = feature.get("geometry")
        if not geo:
            continue
        soort, c = geo["type"], geo["coordinates"]
        huidig["id"] = (id_voorvoegsel + feature_id(feature)) if id_voorvoegsel else None
        huidig["n"] = 0
        st_eig = stijl.eig_uit_2d(eig) if stijl is not None else None

        if soort == "Polygon":
            voeg_vlak_toe(c, st_eig)
        elif soort == "MultiPolygon":
            for polygoon in c:
                voeg_vlak_toe(polygoon, st_eig)
        elif soort == "LineString":
            voeg_lijn_toe(schoon(c, midden_x, midden_y), 2)
        elif soort == "MultiLineString":
            for lijn in c:
                voeg_lijn_toe(schoon(lijn, midden_x, midden_y), 2)
        elif soort == "Point":
            voeg_lijn_toe(punt_symbool(c, midden_x, midden_y), 4)
        elif soort == "MultiPoint":
            for punt in c:
                voeg_lijn_toe(punt_symbool(punt, midden_x, midden_y), 4)
    return vlakken, lijnen


def beschrijf_lijn(lijn):
    p = lijn["coordinates"]
    kortste = min(math.hypot(p[k + 1]["x"] - p[k]["x"], p[k + 1]["y"] - p[k]["y"])
                  for k in range(len(p) - 1))
    return f"{len(p)} punten, kortste zijde {kortste:.4f} m"


def beschrijf_vlak(vlak):
    return (f"{len(vlak['coordinates'])} punten, {len(vlak.get('holes', []))} gaten, "
            f"oppervlak {oppervlak(vlak['coordinates']):.3f} m2")


# ------------------------------------------------------------ Perceelnummers

def _afstand_tot_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _afstand_tot_polygoon(x, y, ringen):
    """Positief binnen het polygoon, negatief erbuiten (afstand tot de dichtstbijzijnde rand)."""
    binnen = False
    kleinste = float("inf")
    for ring in ringen:
        n = len(ring)
        j = n - 1
        for i in range(n):
            ax, ay = ring[i][0], ring[i][1]
            bx, by = ring[j][0], ring[j][1]
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                binnen = not binnen
            kleinste = min(kleinste, _afstand_tot_segment(x, y, ax, ay, bx, by))
            j = i
    return kleinste if binnen else -kleinste


def _ring_oppervlak(ring):
    s = 0.0
    for i in range(len(ring)):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % len(ring)][0], ring[(i + 1) % len(ring)][1]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def labelpunt(ringen, precisie=0.25):
    """Het punt in een polygoon (buitenring + gaten) dat het verst van alle randen ligt.

    Zo valt een label altijd binnen het perceel, ook bij een L-vorm of een gat."""
    buiten = ringen[0]
    xs = [p[0] for p in buiten]
    ys = [p[1] for p in buiten]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    breedte, hoogte = maxx - minx, maxy - miny
    cel = min(breedte, hoogte)
    if cel == 0:
        return minx, miny
    h = cel / 2
    teller = 0
    wachtrij = []

    def cel_maken(x, y, hh):
        d = _afstand_tot_polygoon(x, y, ringen)
        return (-(d + hh * math.sqrt(2)), x, y, hh, d)

    x = minx
    while x < maxx:
        y = miny
        while y < maxy:
            heapq.heappush(wachtrij, (cel_maken(x + h, y + h, h), teller))
            teller += 1
            y += cel
        x += cel

    a = 0.0
    cx = cy = 0.0
    for i in range(len(buiten)):
        x1, y1 = buiten[i][0], buiten[i][1]
        x2, y2 = buiten[(i + 1) % len(buiten)][0], buiten[(i + 1) % len(buiten)][1]
        f = x1 * y2 - x2 * y1
        a += f
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    if a != 0:
        beste = cel_maken(cx / (3 * a), cy / (3 * a), 0)
    else:
        beste = cel_maken(buiten[0][0], buiten[0][1], 0)
    midden_cel = cel_maken(minx + breedte / 2, miny + hoogte / 2, 0)
    if midden_cel[4] > beste[4]:
        beste = midden_cel

    while wachtrij:
        (cel_t, _) = heapq.heappop(wachtrij)
        if cel_t[4] > beste[4]:
            beste = cel_t
        if -cel_t[0] - beste[4] <= precisie:
            continue
        hh = cel_t[3] / 2
        for dx in (-hh, hh):
            for dy in (-hh, hh):
                teller += 1
                heapq.heappush(wachtrij, (cel_maken(cel_t[1] + dx, cel_t[2] + dy, hh), teller))
    return beste[1], beste[2]


def perceel_teksten(features, midden_x, midden_y):
    """Een tekst per perceel (sectie en perceelnummer), op het punt dat het verst van de grenzen ligt."""
    teksten = []
    met_verschuiving = met_rotatie = 0
    voorbeelden = []
    for feature in features:
        eig = feature.get("properties") or {}
        geo = feature.get("geometry")
        nummer = eig.get("perceelnummer")
        if not geo or nummer is None:
            continue
        if geo["type"] == "Polygon":
            polygonen = [geo["coordinates"]]
        elif geo["type"] == "MultiPolygon":
            polygonen = geo["coordinates"]
        else:
            continue
        polygonen = [p for p in polygonen if p and len(p[0]) >= 3]
        if not polygonen:
            continue
        grootste = max(polygonen, key=lambda p: _ring_oppervlak(p[0]))
        x, y = labelpunt(grootste)
        try:
            tekst = PERCEELTEKST_FORMAAT.format(
                sectie=eig.get("sectie") or "", perceelnummer=nummer,
                gemeente=eig.get("kadastrale_gemeente_waarde") or "").strip()
        except (KeyError, IndexError, ValueError):
            tekst = f"{eig.get('sectie') or ''} {nummer}".strip()
        teksten.append({"x": x - midden_x, "y": y - midden_y, "tekst": tekst})

        dx = eig.get("perceelnummer_verschuiving_delta_x")
        dy = eig.get("perceelnummer_verschuiving_delta_y")
        rot = eig.get("perceelnummer_rotatie")
        if dx or dy:
            met_verschuiving += 1
        if rot:
            met_rotatie += 1
        if len(voorbeelden) < 3:
            voorbeelden.append(f"{tekst}: verschuiving ({dx}, {dy}), rotatie {rot}")
    if teksten:
        print(f"Perceelnummers: {len(teksten)} percelen, {met_verschuiving} met verschuiving, "
              f"{met_rotatie} met rotatie in de data (nog niet toegepast)")
        for v in voorbeelden:
            print("   voorbeeld", v)
    return teksten


_TEKSTVELDEN = ("tekst", "label", "openbareruimtenaam", "openbare_ruimte_naam", "straatnaam", "naam", "openbareruimte")
_HOEKVELDEN = ("hoek", "orientatie", "oriëntatie", "rotatie", "angle")


def straatnaam_teksten(features, midden_x, midden_y):
    """Een tekst per labelpunt van de BGT (collectie openbareruimtelabel): de straatnaam en de draaiing (hoek) van het label.

    De veldnamen worden herkend (tekst, label, naam, ...); het eerste punt wordt in het log getoond. De hoek staat in graden;
    een tekst die ondersteboven zou staan, wordt een halve slag gedraaid zodat hij leesbaar blijft."""
    teksten = []
    zonder_naam = 0
    gezien = set()
    eerste = True
    for f in features:
        eig = f.get("properties") or {}
        geo = f.get("geometry") or {}
        if eerste:
            eerste = False
            print("   velden van een label: " + ", ".join(f"{k}={str(v)[:30]}" for k, v in list(eig.items())[:14]))
        if geo.get("type") == "Point":
            punten = [geo.get("coordinates")]
        elif geo.get("type") == "MultiPoint":
            punten = geo.get("coordinates") or []
        else:
            continue
        naam = ""
        lage = {str(k).lower(): v for k, v in eig.items()}
        for k_ in _TEKSTVELDEN:
            v = lage.get(k_)
            if isinstance(v, str) and v.strip():
                naam = v.strip()
                break
        if not naam:                                  # een ander veld met een naam of tekst erin
            for k_, v in lage.items():
                if isinstance(v, str) and v.strip() and any(w in k_ for w in ("naam", "tekst", "label")) \
                        and not any(w in k_ for w in ("id", "type", "status", "bag")):
                    naam = v.strip()
                    break
        if not naam:
            zonder_naam += 1
            continue
        hoek = 0.0
        for k_ in _HOEKVELDEN:
            v = lage.get(k_)
            if isinstance(v, (int, float)):
                hoek = float(v)
                break
        hoek = hoek % 360.0
        if 90.0 < hoek <= 270.0:
            hoek -= 180.0                              # leesbaar: nooit ondersteboven
        if hoek > 270.0:
            hoek -= 360.0
        for c in punten:
            if not c or len(c) < 2:
                continue
            sleutel = (naam, round(c[0], 1), round(c[1], 1))
            if sleutel in gezien:
                continue
            gezien.add(sleutel)
            teksten.append({"x": c[0] - midden_x, "y": c[1] - midden_y, "tekst": naam, "hoek": math.radians(hoek), "uitlijning": "Center"})
    if zonder_naam:
        print(f"   {zonder_naam} labels zonder naam overgeslagen.")
    return teksten


def importeer_straatnamen_uit_venster(gebied):
    """Straatnamen als tekst op de laag BGT_straatnamen (hoogte STRAATNAAM_HOOGTE, pen STRAATNAAM_PEN)."""
    print("\n=== Straatnamen ===")
    if not BESCHIKBAAR["tekst"]:
        print("Straatnamen overgeslagen: deze versie van de add-on kan geen teksten maken.")
        return 0
    try:
        features = haal_features("bgt", "openbareruimtelabel", *gebied)
    except Exception as fout:
        print(f"Straatnamen ophalen mislukt: {fout}")
        return 0
    print(f"{len(features)} labelpunten in de BGT voor dit gebied.")
    if GEOREFERENTIE == "rd":
        midden_x = midden_y = 0
    else:
        midden_x, midden_y = (gebied[0] + gebied[2]) / 2, (gebied[1] + gebied[3]) / 2
    teksten = straatnaam_teksten(features, midden_x, midden_y)
    if not teksten:
        print("Geen straatnamen gevonden.")
        return 0
    for t in teksten[:3]:
        print(f"   bijvoorbeeld: '{t['tekst']}' bij ({t['x']:.1f}, {t['y']:.1f}), draaiing {math.degrees(t['hoek']):.0f} graden")
    ok, fout = teken_teksten(STRAATNAAMLAAG, teksten, STRAATNAAM_HOOGTE, STRAATNAAM_PEN)
    print(f"{ok} straatnamen als tekst ({fout} mislukt), op laag {STRAATNAAMLAAG}, hoogte {STRAATNAAM_HOOGTE:g}, pen {STRAATNAAM_PEN}. "
          f"Teksten die al op dezelfde plek staan, worden bij nogmaals importeren overgeslagen.")
    return ok


# ------------------------------------------------------- Geen dubbele 2D-elementen
#
# Vullingen krijgen een Element-ID (bron-laag-BGT-id) en worden overgeslagen als dat ID al in het project staat.
# Polylijnen hebben in Archicad geen ID: die worden herkend aan hun geometrie (coordinaten op 1 cm afgerond, beginpunt en richting
# genormaliseerd). Teksten worden herkend aan hun plek (op 1 cm afgerond) op dezelfde laag.

def feature_id(feature):
    """Een vaste naam voor een BGT- of kadaster-object: het id uit de bron, anders een controlegetal van de geometrie."""
    eig = feature.get("properties") or {}
    fid = feature.get("id") or eig.get("lokaal_id") or eig.get("identificatie_lokaal_id") or eig.get("identificatie")
    if fid:
        return re.sub(r"[^0-9A-Za-z._-]+", "_", str(fid))
    return "g" + format(zlib.crc32(json.dumps(feature.get("geometry"), sort_keys=True).encode()) & 0xFFFFFFFF, "08x")


def _cm(v):
    """Een coordinaat in vakjes van 1 cm. De grens ligt niet op een halve centimeter maar op een kwart erover (floor(v*100 + 0,25)):
    brongegevens hebben millimeters en puntsymbolen liggen op een vaste afstand van het punt, dus met gewoon afronden liggen veel
    hoekpunten precies op een grens en kan een afwijking van een fractie een element als nieuw laten gelden."""
    return math.floor(v * 100 + 0.25)


def _punten_sleutel(punten):
    """Sleutel van een rij punten [(x, y)]: op 1 cm; gesloten ringen met het kleinste punt als begin; richting vrij."""
    r = [(_cm(x), _cm(y)) for x, y in punten]
    if len(r) > 1 and r[0] == r[-1]:
        r.pop()
        k = r.index(min(r))
        a = r[k:] + r[:k]
        b = [a[0]] + a[:0:-1]
        return ("g", tuple(min(a, b)))
    return ("o", tuple(min(r, r[::-1])))


def lijn_sleutel(lijn):
    return _punten_sleutel([(p["x"], p["y"]) for p in lijn["coordinates"]])


def _naar_rd_xy(x, y):
    return naar_rd(x, y)[:2]


def bestaande_vlak_ids():
    """De Element-ID's van alle vullingen die al in het project staan."""
    r = tapir("GetDetailsOfElements", {"types": ["Hatch"], "withDetails": False})
    d = pak(r).get("detailsOfElements", []) if r.get("succeeded") else []
    return {x["id"] for x in d if isinstance(x, dict) and x.get("id")}


def bestaande_lijnsleutels(laag_index):
    """De sleutels van de polylijnen die al op deze laag staan."""
    r = tapir("GetDetailsOfElements", {"types": ["Polyline"], "layerIndices": [laag_index]})
    d = pak(r).get("detailsOfElements", []) if r.get("succeeded") else []
    uit = set()
    for x in d:
        if not isinstance(x, dict) or x.get("layerIndex") != laag_index:
            continue
        for c in (x.get("details") or {}).get("contours", [])[:1]:
            pts = [_naar_rd_xy(p["x"], p["y"]) for p in c.get("points", [])]
            if len(pts) >= 2:
                uit.add(_punten_sleutel(pts))
    return uit


def bestaande_tekstplekken(laag_index):
    """De plekken (op 1 cm afgerond, in RD) van de teksten die al op deze laag staan."""
    r = tapir("GetDetailsOfElements", {"types": ["Text"], "layerIndices": [laag_index]})
    d = pak(r).get("detailsOfElements", []) if r.get("succeeded") else []
    uit = set()
    for x in d:
        loc = (x.get("details") or {}).get("location") if isinstance(x, dict) and x.get("layerIndex") == laag_index else None
        if loc:
            rx, ry = _naar_rd_xy(loc["x"], loc["y"])
            uit.add((_cm(rx), _cm(ry)))
    return uit


def teken_teksten(laagnaam, teksten, hoogte, pen):
    if not BESCHIKBAAR["tekst"]:
        return 0, 0
    laag_index = zorg_voor_laag(laagnaam)
    try:
        aanwezig = bestaande_tekstplekken(laag_index)
    except Exception as fout:
        aanwezig = set()
        print(f"{laagnaam}: de bestaande teksten lezen mislukt ({fout}); dubbelen worden niet herkend.")
    if aanwezig:
        nieuw = [t for t in teksten if (_cm(t["x"]), _cm(t["y"])) not in aanwezig]
        if len(nieuw) < len(teksten):
            print(f"{laagnaam}: {len(teksten) - len(nieuw)} teksten staan al op die plek en worden overgeslagen.")
        teksten = nieuw
    gelukt = mislukt = 0
    for i in range(0, len(teksten), 100):
        batch = [dict({"floorIndex": 0, "coordinate": {"x": t["x"], "y": t["y"]},
                       "text": t["tekst"], "height": hoogte,
                       "layerIndex": laag_index, "pen": pen},
                      **({"angle": t["hoek"]} if t.get("hoek") else {}), **({"justification": t["uitlijning"]} if t.get("uitlijning") else {}))
                 for t in teksten[i:i + 100]]
        r = tapir("CreateTexts", {"textsData": batch})
        if not r.get("succeeded"):
            print(f"{laagnaam}: CreateTexts fout:", str(r)[:300])
            mislukt += len(batch)
            continue
        for e in pak(r).get("elements", []):
            if "elementId" in e:
                gelukt += 1
            else:
                mislukt += 1
                if mislukt <= 3:
                    print(f"{laagnaam}: tekst mislukt:", str(e)[:200])
    return gelukt, mislukt


# ------------------------------------------------------------------ Tekenen

def herstel_vlak(laag, vlak):
    """Laat Archicad een geweigerd vlak herstellen (bijvoorbeeld een gat dat de rand raakt)
    en tekent het resultaat. Geeft True als er minstens een vulling is aangemaakt."""
    invoer = {
        "polygonCoordinates": vlak["coordinates"],
        "polygonArcs": [],
        "holes": [{"polygonCoordinates": h["polygonOutline"], "polygonArcs": []}
                  for h in vlak.get("holes", [])],
    }
    try:
        r = tapir("RegularizePolygons", {"polygons": [invoer]})
    except Exception as fout:
        print(f"{laag}: RegularizePolygons mislukt: {fout}")
        return False
    resultaten = pak(r).get("results") or []
    polygonen = (resultaten[0].get("polygons") or []) if resultaten else []
    if not polygonen:
        return False

    basis = {k: v for k, v in vlak.items() if k not in ("coordinates", "arcs", "holes")}
    gelukt = 0
    for deel_nr, pg in enumerate(polygonen):
        if pg.get("polygonArcs"):
            return False  # bogen kunnen we hier niet doorgeven
        buiten = pg.get("polygonCoordinates") or []
        if len(buiten) < 3:
            continue
        element = dict(basis)
        if basis.get("id") and deel_nr > 0:
            element["id"] = f"{basis['id']}-r{deel_nr}"       # elk deel een eigen ID
        element["coordinates"] = buiten
        element["arcs"] = []
        gaten = []
        for h in pg.get("holes") or []:
            punten = h.get("polygonOutline") or h.get("polygonCoordinates")
            if punten and len(punten) >= 3:
                gaten.append({"polygonOutline": punten})
        if gaten:
            element["holes"] = gaten
        r2 = tapir("CreateHatches", {"hatchesData": [element]})
        e = (pak(r2).get("elements") or [{}])[0]
        if "elementId" in e:
            gelukt += 1
        else:
            print(f"{laag}: hersteld vlak werd door Archicad geweigerd:", str(e or r2)[:200])
    if gelukt and gelukt < len(polygonen):
        print(f"{laag}: let op, van een geweigerd vlak zijn {gelukt} van de {len(polygonen)} "
              f"delen getekend")
    return gelukt > 0


def teken_vlakken(laag, vlakken):
    """Geeft (gelukt, mislukt, zonder_gaten). Geweigerde vlakken worden eerst hersteld met
    RegularizePolygons; lukt dat niet, dan wordt het vlak zonder gaten getekend."""
    gelukt = mislukt = zonder_gaten = hersteld = 0
    for i in range(0, len(vlakken), 100):
        batch = vlakken[i:i + 100]
        r = tapir("CreateHatches", {"hatchesData": batch})
        if not r.get("succeeded"):
            print(f"{laag}: CreateHatches fout:", str(r)[:400])
            mislukt += len(batch)
            continue
        antwoorden = pak(r).get("elements", [])
        opnieuw = []
        for j, e in enumerate(antwoorden):
            if "elementId" in e:
                gelukt += 1
            else:
                opnieuw.append((batch[j], e))
        for vlak, fout in opnieuw:
            if herstel_vlak(laag, vlak):
                gelukt += 1
                hersteld += 1
                continue
            if "holes" in vlak:
                zonder = {k: v for k, v in vlak.items() if k != "holes"}
                r2 = tapir("CreateHatches", {"hatchesData": [zonder]})
                e2 = (pak(r2).get("elements") or [{}])[0]
                if "elementId" in e2:
                    gelukt += 1
                    zonder_gaten += 1
                    continue
            mislukt += 1
            if mislukt <= 3:
                print(f"{laag}: vlak mislukt ({beschrijf_vlak(vlak)}):", str(fout)[:200])
    if hersteld:
        print(f"{laag}: {hersteld} vlakken hersteld met RegularizePolygons")
    return gelukt, mislukt, zonder_gaten


def teken_lijnen(laag, lijnen):
    gelukt = mislukt = 0
    for i in range(0, len(lijnen), 100):
        batch = lijnen[i:i + 100]
        r = tapir("CreatePolylines", {"polylinesData": batch})
        if not r.get("succeeded"):
            print(f"{laag}: CreatePolylines fout:", str(r)[:300])
            mislukt += len(batch)
            continue
        for j, e in enumerate(pak(r).get("elements", [])):
            if "elementId" in e:
                gelukt += 1
            else:
                mislukt += 1
                if mislukt <= 3:
                    print(f"{laag}: lijn mislukt:", beschrijf_lijn(batch[j]))
    return gelukt, mislukt


# ------------------------------------------------------- Bestemmingsplannen

def gml_uit_zip(pad_zip, token):
    """Haalt het grootste gml-bestand uit een zip. Geeft (pad, opmerking)."""
    with zipfile.ZipFile(pad_zip) as z:
        leden = [i for i in z.infolist()
                 if i.filename.lower().endswith(".gml") and not i.is_dir()]
        if not leden:
            raise ValueError("Er zit geen gml-bestand in deze zip.")
        lid = max(leden, key=lambda i: i.file_size)
        if lid.file_size > MAX_PLAN_MB * 1024 * 1024:
            raise ValueError(f"Het gml-bestand in de zip is groter dan {MAX_PLAN_MB} MB.")
        doel = os.path.join(UPLOAD_MAP, token + ".gml")
        with z.open(lid) as bron, open(doel, "wb") as uit:
            shutil.copyfileobj(bron, uit)
    opmerking = None
    if len(leden) > 1:
        opmerking = (f"De zip bevat {len(leden)} gml-bestanden, het grootste is gebruikt "
                     f"({os.path.basename(lid.filename)}).")
    return doel, opmerking


def verwerk_plan_upload(tijdelijk, naam):
    """Controleert het ontvangen bestand en geeft de gegevens voor het kaartvenster terug.

    Er wordt telkens maar een plan bewaard: een nieuw plan vervangt het vorige."""
    if plan_import is None:
        return {"fout": "plan_import.py staat niet in dezelfde map als kaart.py."}
    token = uuid.uuid4().hex
    opmerking = None
    pad = None
    try:
        if zipfile.is_zipfile(tijdelijk):
            pad, opmerking = gml_uit_zip(tijdelijk, token)
        else:
            pad = os.path.join(UPLOAD_MAP, token + ".gml")
            os.replace(tijdelijk, pad)
        meta, dekking = plan_import.plan_dekking(pad)
        if not dekking:
            raise ValueError("Geen plangebied in dit bestand gevonden. "
                             "Is het wel een bestemmingsplan?")
    except Exception as fout:
        if pad and os.path.exists(pad):
            os.remove(pad)
        return {"fout": f"Dit lijkt geen bruikbaar bestemmingsplan (IMRO-gml): {fout}"}
    finally:
        if os.path.exists(tijdelijk):
            os.remove(tijdelijk)

    for oud in PLANNEN.values():  # het vorige plan opruimen
        if os.path.exists(oud["pad"]):
            os.remove(oud["pad"])
    PLANNEN.clear()
    PLANNEN[token] = {"pad": pad, "naam": naam}
    return {"token": token, "xmin": dekking[0], "ymin": dekking[1],
            "xmax": dekking[2], "ymax": dekking[3],
            "titel": meta.get("datasetTitel"), "datum": meta.get("creatiedatum"),
            "opmerking": opmerking}


def ontvang_plan(rfile, lengte, naam):
    tijdelijk = os.path.join(UPLOAD_MAP, uuid.uuid4().hex + ".upload")
    resterend = lengte
    with open(tijdelijk, "wb") as f:
        while resterend > 0:
            blok = rfile.read(min(1024 * 1024, resterend))
            if not blok:
                break
            f.write(blok)
            resterend -= len(blok)
    return verwerk_plan_upload(tijdelijk, os.path.basename(naam or "plan.gml"))


def importeer_plan_uit_venster(token, gebied, teksten):
    if plan_import is None:
        print("Bestemmingsplan overgeslagen: plan_import.py staat niet naast kaart.py.")
        return 0
    if GEOREFERENTIE != "rd":
        print('Bestemmingsplan overgeslagen: zet GEOREFERENTIE in kaart.py op "rd".')
        return 0
    plan = PLANNEN.get(token or "")
    if not plan or not os.path.isfile(plan["pad"]):
        print("Bestemmingsplan niet meer beschikbaar, kies het bestand opnieuw in het venster.")
        return 0
    try:
        return plan_import.importeer_plan(sys.modules[__name__], plan["pad"], gebied, teksten)
    except Exception as fout:
        print("Bestemmingsplan importeren mislukt:", fout)
        return 0


class PlattegrondActief:
    """Zorgt dat de plattegrond (verdieping 0) het actieve venster is zolang het blok duurt, en zet daarna het
    oorspronkelijke venster terug (bijvoorbeeld het 3D-venster).

    Lijnen, vlakken, teksten en meshes kunnen alleen in de plattegrond worden aangemaakt; in een 3D-venster
    mislukken ze. Staat de plattegrond al open, dan gebeurt er niets."""

    def __enter__(self):
        self.oud = None
        try:
            r = tapir("GetCurrentWindowType")
            huidig = pak(r) if r.get("succeeded") else {}
        except Exception:
            huidig = {}
        soort = str(huidig.get("currentWindowType", ""))
        if soort and soort.lower() != "floorplan":
            r = tapir("ChangeWindow", {"windowType": "FloorPlan", "storyIndex": 0})
            if r.get("succeeded"):
                self.oud = huidig
                print(f"Het actieve venster was '{soort}'; gewisseld naar de plattegrond (verdieping 0).")
            else:
                print(f"LET OP: het actieve venster is '{soort}' en wisselen naar de plattegrond lukte niet "
                      f"({str(r.get('error', r))[:150]}). Wissel zelf naar de plattegrond; anders mislukken "
                      f"lijnen, vlakken, teksten en meshes.")
        return self

    def __exit__(self, soort, waarde, tb):
        if self.oud:
            oud_type = str(self.oud.get("currentWindowType", ""))
            if oud_type not in ("3DModel", "FloorPlan"):
                print(f"Het oorspronkelijke venster ({oud_type}) kan niet automatisch worden teruggezet; "
                      f"wissel zelf terug in Archicad.")
                return False
            try:
                r = tapir("ChangeWindow", {"windowType": oud_type})
                if r.get("succeeded"):
                    print("Het oorspronkelijke venster is teruggezet.")
                else:
                    print("Het oorspronkelijke venster terugzetten lukte niet; wissel zelf terug in Archicad.")
            except Exception as fout:
                print("Het oorspronkelijke venster terugzetten lukte niet:", fout)
        return False


def importeer_gebouwen_uit_venster(gebied, materiaal, op_nul=False, soort="gebouwen", stijlen=False):
    if drie_d is None:
        print("3D-gebouwen overgeslagen: drie_d.py ontbreekt.")
        return 0
    if GEOREFERENTIE != "rd":
        print('3D-gebouwen overgeslagen: zet GEOREFERENTIE in kaart.py op "rd".')
        return 0
    if not BESCHIKBAAR["gebouwen"]:
        print("\n3D-gebouwen zijn nog niet beschikbaar in de add-on.")
        return 0
    print("\n=== 3D-gebouwen ===")
    try:
        return drie_d.importeer_gebouwen(sys.modules[__name__], gebied, materiaal, op_nul, soort, stijlen)
    except Exception as fout:
        print("3D-gebouwen importeren mislukt:", fout)
        return 0


def importeer_bomen_uit_venster(gebied, object_naam, vast_niveau=None):
    if bomen is None:
        print("3D-bomen overgeslagen: bomen.py (met terrein.py en drie_d.py) staat niet naast kaart.py.")
        return 0
    if GEOREFERENTIE != "rd":
        print('3D-bomen overgeslagen: zet GEOREFERENTIE in kaart.py op "rd".')
        return 0
    print("\n=== 3D-bomen ===")
    try:
        uitkomst = bomen.plaats_bomen(
            sys.modules[__name__], gebied,
            {"object": (object_naam or "").strip() or bomen.STANDAARD_OBJECT, "max": 0, "z": vast_niveau},
            voortgang=meld_voortgang_bomen, stop=moet_stoppen)
        return uitkomst["gelukt"]
    except Exception as fout:
        print("3D-bomen importeren mislukt:", fout)
        return 0


def meld_voortgang_bomen(tekst, fractie=None):
    binnen = BOMEN_VOORTGANG["binnen"]
    if binnen:
        binnen(tekst, fractie if fractie is not None else 0.0)


BOMEN_VOORTGANG = {"binnen": None}


def importeer_bouwdelen_uit_venster(gebied, vast_niveau=None, stijlen=False):
    if bouwdelen is None or bomen is None:
        print("3D-bouwdelen overgeslagen: bouwdelen.py (met bomen.py, terrein.py, drie_d.py en stijl.py) staat niet naast kaart.py.")
        return 0
    if GEOREFERENTIE != "rd":
        print('3D-bouwdelen overgeslagen: zet GEOREFERENTIE in kaart.py op "rd".')
        return 0
    print("\n=== 3D-bouwdelen ===")
    try:
        uitkomst = bouwdelen.plaats_bouwdelen(sys.modules[__name__], gebied, {"z": vast_niveau, "stijl": stijlen}, voortgang=meld_voortgang_bomen, stop=moet_stoppen)
        return uitkomst["gelukt"]
    except Exception as fout:
        print(f"3D-bouwdelen mislukt: {fout}")
        return 0


def importeer_groen_uit_venster(gebied, object_naam, bos, heesters, vast_niveau=None, maten=None):
    if groen is None or bomen is None:
        print("3D-groenvlakken overgeslagen: groen.py (met bomen.py, terrein.py, drie_d.py en stijl.py) staat niet naast kaart.py.")
        return 0
    if GEOREFERENTIE != "rd":
        print('3D-groenvlakken overgeslagen: zet GEOREFERENTIE in kaart.py op "rd".')
        return 0
    print("\n=== 3D-groenvlakken ===")
    try:
        uitkomst = groen.plaats_groen(
            sys.modules[__name__], gebied,
            {"object": (object_naam or "").strip() or groen.STANDAARD_OBJECT, "z": vast_niveau, "bos": bool(bos), "heesters": bool(heesters), "maten": maten},
            voortgang=meld_voortgang_bomen, stop=moet_stoppen)
        return uitkomst["gelukt"]
    except Exception as fout:
        print(f"3D-groenvlakken mislukt: {fout}")
        return 0


def importeer_lichtmasten_uit_venster(gebied, object_naam, vast_niveau=None):
    if lichtmasten is None or bomen is None:
        print("3D-lichtmasten overgeslagen: lichtmasten.py (met bomen.py, terrein.py en drie_d.py) staat niet naast kaart.py.")
        return 0
    if GEOREFERENTIE != "rd":
        print('3D-lichtmasten overgeslagen: zet GEOREFERENTIE in kaart.py op "rd".')
        return 0
    print("\n=== 3D-lichtmasten ===")
    try:
        uitkomst = lichtmasten.plaats_lichtmasten(
            sys.modules[__name__], gebied,
            {"object": (object_naam or "").strip() or lichtmasten.STANDAARD_OBJECT, "z": vast_niveau},
            voortgang=meld_voortgang_bomen, stop=moet_stoppen)
        return uitkomst["gelukt"]
    except Exception as fout:
        print(f"3D-lichtmasten mislukt: {fout}")
        return 0


def importeer_terrein_uit_venster(gebied, naadsluiting=True, overslaan="", skirt=None, diepte=None, dekken=True, vlak=None, naadmax=None, stijlen=False, uitschieter=None):
    if terrein is None:
        print("3D-terrein overgeslagen: terrein.py ontbreekt.")
        return 0
    if GEOREFERENTIE != "rd":
        print('3D-terrein overgeslagen: zet GEOREFERENTIE in kaart.py op "rd".')
        return 0
    if not BESCHIKBAAR["terrein"]:
        print("\n3D-terrein is nog niet beschikbaar in de add-on.")
        return 0
    print("\n=== 3D-terrein ===")
    try:
        sla_over = [d.strip() for d in str(overslaan).replace("\n", ";").split(";") if d.strip()]
        if sla_over:
            print("Typen die worden overgeslagen:", ", ".join(sla_over))
        return terrein.importeer_terrein(sys.modules[__name__], gebied, naadsluiting=naadsluiting,
                                         sla_over=sla_over, skirt=skirt, diepte=diepte, dekken=dekken, vlak=vlak, naadmax=naadmax, stijlen=stijlen, uitschieter=uitschieter)
    except Exception as fout:
        print("3D-terrein importeren mislukt:", fout)
        return 0


SERVER = {"poort": SERVER_POORT}
JOB = {"id": 0, "status": "inactief", "tekst": "", "fractie": 0.0, "aantal": None, "fout": None, "stop": False,
       "start": None, "einde": None, "fases": []}
JOB_SLOT = threading.Lock()


def meld_voortgang(tekst, fractie=None):
    with JOB_SLOT:
        JOB["tekst"] = tekst
        if fractie is not None:
            JOB["fractie"] = max(0.0, min(1.0, fractie))


def moet_stoppen():
    return bool(JOB["stop"])


def blokken_2d(gebied, blok=BLOK_2D):
    """De blokken (op een vast raster) waarin de 2D-lagen worden opgehaald."""
    x0, y0, x1, y1 = gebied
    uit = []
    for j in range(int(math.floor(y0 / blok)), int(math.floor((y1 - 1e-9) / blok)) + 1):
        for i in range(int(math.floor(x0 / blok)), int(math.floor((x1 - 1e-9) / blok)) + 1):
            uit.append((max(x0, i * blok), max(y0, j * blok), min(x1, (i + 1) * blok), min(y1, (j + 1) * blok)))
    return uit


def importeer(aanvraag):
    """De 3D-gebouwen (Morphs) en het terrein (Meshes) worden gemaakt in het venster dat actief is: dat mag ook een
    3D-venster zijn. Lijnen, vlakken en teksten kunnen alleen in de plattegrond worden gemaakt; alleen als daarvoor
    iets is gekozen, wisselen we naar de plattegrond (en daarna weer terug).

    Een groot gebied wordt in blokken verwerkt; de voortgang staat in JOB zodat de webpagina die kan tonen."""
    x_min, y_min, x_max, y_max = aanvraag["xmin"], aanvraag["ymin"], aanvraag["xmax"], aanvraag["ymax"]
    print(f"PDOK Import versie {VERSIE}")
    if stijl is not None and (aanvraag.get("stijl2d") or aanvraag.get("stijl3d") or aanvraag.get("verfijnd2d")):
        regels_, eigen_, fout_ = stijl.laad()
        n_deel_ = sum(1 for r in regels_ if r.get("deellaag"))
        print(f"Stijlen: {'je eigen bestand' if eigen_ else 'de standaardtabel'} met {len(regels_)} regels" + (f", {n_deel_} met een deellaag" if aanvraag.get("verfijnd2d") else "")
              + (f" - LET OP: {fout_}" if fout_ else ""))
        if aanvraag.get("verfijnd2d") and not n_deel_:
            print("LET OP: geen enkele stijlregel heeft een deellaag, dus de 2D-vlakken blijven op de laag van hun BGT-laag. Gebruik 'Stijlbestand bijwerken' of 'Standaardstijlen herstellen'.")
    if aanvraag.get("bomen"):
        naam = (aanvraag.get("boomobject") or "").strip() or (bomen.STANDAARD_OBJECT if bomen is not None else "")
        bekend = bibliotheek_namen()
        if bekend is not None:
            gevonden = BIBLIOTHEEK["klein"].get(naam.casefold())
            if gevonden is None:
                raise RuntimeError(f"Het bibliotheekobject '{naam}' staat niet in de geladen bibliotheek. Zoek het in het vak bij de bomen en kies een naam uit de lijst.")
            aanvraag = dict(aanvraag, boomobject=gevonden)          # met de hoofdletters zoals de bibliotheek ze heeft
    if aanvraag.get("groen"):
        naam = (aanvraag.get("groenobject") or "").strip() or (groen.STANDAARD_OBJECT if groen is not None else "")
        bekend = bibliotheek_namen()
        if bekend is not None:
            gevonden = BIBLIOTHEEK["klein"].get(naam.casefold())
            if gevonden is None:
                raise RuntimeError(f"Het bibliotheekobject '{naam}' staat niet in de geladen bibliotheek. Zoek het in het vak bij de groenvlakken en kies een naam uit de lijst.")
            aanvraag = dict(aanvraag, groenobject=gevonden)
    if aanvraag.get("lichtmasten"):
        naam = (aanvraag.get("lichtobject") or "").strip() or (lichtmasten.STANDAARD_OBJECT if lichtmasten is not None else "")
        bekend = bibliotheek_namen()
        if bekend is not None:
            gevonden = BIBLIOTHEEK["klein"].get(naam.casefold())
            if gevonden is None:
                raise RuntimeError(f"Het bibliotheekobject '{naam}' staat niet in de geladen bibliotheek. Zoek de lamp in het vak bij de lichtmasten en kies een naam uit de lijst.")
            aanvraag = dict(aanvraag, lichtobject=gevonden)
    lees_virtueel_nulpunt()                     # de verschuiving van het virtuele nulpunt (wordt in laad_projectlocatie meegenomen)
    try:                                        # alleen om te loggen (diagnose van de positie); er wordt niets mee omgerekend
        _r = _tapir_ruw("GetSurveyPointTransformation")
        _l = pak(_r).get("projectToSurvey") if _r.get("succeeded") else None
        print("Diagnose Survey Point (projectToSurvey): " + (", ".join(f"{float(w):.4f}" for w in _l) if _l else "niet te lezen"))
    except Exception as _f:
        print(f"Diagnose Survey Point niet te lezen: {_f}")
    laad_projectlocatie()                       # het Survey Point: bepaalt hoe RD naar het project wordt omgerekend (nu uit)
    if _T is not None or PROJECT["actief"]:
        print(PROJECT["tekst"])
    if PROJECT["waarschuwing"]:
        print("LET OP: " + PROJECT["waarschuwing"])
        gx, gy = round((x_min + x_max) / 2, -2), round((y_min + y_max) / 2, -2)
        print(f"   Voorbeeld voor dit gebied: wil je het projectnulpunt op RD ({gx:.0f}, {gy:.0f}), zet dan Easting op {-gx:.0f} en "
              f"Northing op {-gy:.0f} meter (Elevation 0). Staat je project op millimeters, vul dan {-gx * 1000:.0f} en {-gy * 1000:.0f} in, "
              f"of zet de lengte-eenheid tijdelijk op meters.")
    if (x_max - x_min) > MAX_ZIJDE or (y_max - y_min) > MAX_ZIJDE:
        raise ValueError(f"Gebied te groot, maximaal {MAX_ZIJDE} x {MAX_ZIJDE} meter.")
    onderdelen = [n for n, aan in (("3D-gebouwen", aanvraag.get("gebouwen")), ("3D-terrein", aanvraag.get("terrein")),
                                   ("3D-scheidingen", aanvraag.get("scheidingen")), ("3D-bouwdelen", aanvraag.get("bouwdelen")),
                                   ("3D-bomen", aanvraag.get("bomen")), ("3D-groenvlakken", aanvraag.get("groen")), ("3D-lichtmasten", aanvraag.get("lichtmasten")),
                                   ("bestemmingsplan", aanvraag.get("plan")),
                   ("straatnamen", aanvraag.get("straatnamen")), ("2D-lagen", aanvraag.get("lagen")))
                  if aan]
    stap = {"i": -1}
    print(f"Gebied in RD: x {x_min:.0f} tot {x_max:.0f}, y {y_min:.0f} tot {y_max:.0f}  "
          f"({(x_max - x_min) / 1000:.2f} x {(y_max - y_min) / 1000:.2f} km)")

    def begin(tekst):
        stap["i"] += 1
        meld_voortgang(tekst, stap["i"] / max(1, len(onderdelen)))

    def binnen(tekst, f):
        meld_voortgang(tekst, (stap["i"] + f) / max(1, len(onderdelen)))

    if terrein is not None:
        terrein.VOORTGANG = binnen
        terrein.STOP = moet_stoppen
    totaal = 0
    JOB["fases"] = []
    start_alles = time.time()

    def tijd(naam, functie):
        """Voert een onderdeel uit en bewaart hoe lang het duurde (voor de timer in het palet en de samenvatting)."""
        t0 = time.time()
        try:
            return functie()
        finally:
            JOB["fases"].append([naam, round(time.time() - t0, 1)])

    try:
        totaal = _importeer_onderdelen(aanvraag, begin, binnen, tijd, (x_min, y_min, x_max, y_max))
    finally:
        if JOB["fases"]:
            print("\nDuur: " + ", ".join(f"{n} {_duur(sec)}" for n, sec in JOB["fases"]) + f" - totaal {_duur(time.time() - start_alles)}")
    return totaal


def _duur(seconden):
    seconden = int(round(seconden))
    if seconden >= 3600:
        return f"{seconden // 3600}:{seconden % 3600 // 60:02d}:{seconden % 60:02d}"
    return f"{seconden // 60}:{seconden % 60:02d}"


def _importeer_onderdelen(aanvraag, begin, binnen, tijd, gebied):
    x_min, y_min, x_max, y_max = gebied
    totaal = 0
    if aanvraag.get("gebouwen"):
        begin("3D-gebouwen")
        totaal += tijd("3D-gebouwen", lambda: _importeer(aanvraag, "gebouwen"))
    if aanvraag.get("terrein") and not moet_stoppen():
        begin("3D-terrein")
        totaal += tijd("3D-terrein", lambda: _importeer(aanvraag, "terrein"))     # wisselt alleen zelf van venster als meshes mislukken
    if aanvraag.get("scheidingen") and not moet_stoppen():
        begin("3D-scheidingen")
        totaal += tijd("3D-scheidingen", lambda: _importeer(aanvraag, "scheidingen"))
    if aanvraag.get("bouwdelen") and not moet_stoppen():
        begin("3D-bouwdelen")
        BOMEN_VOORTGANG["binnen"] = binnen
        try:
            totaal += tijd("3D-bouwdelen", lambda: _importeer(aanvraag, "bouwdelen"))
        finally:
            BOMEN_VOORTGANG["binnen"] = None
    if aanvraag.get("bomen") and not moet_stoppen():
        begin("3D-bomen")
        BOMEN_VOORTGANG["binnen"] = binnen
        try:
            totaal += tijd("3D-bomen", lambda: _importeer(aanvraag, "bomen"))
        finally:
            BOMEN_VOORTGANG["binnen"] = None
    if aanvraag.get("groen") and not moet_stoppen():
        begin("3D-groenvlakken")
        BOMEN_VOORTGANG["binnen"] = binnen
        try:
            totaal += tijd("3D-groenvlakken", lambda: _importeer(aanvraag, "groen"))
        finally:
            BOMEN_VOORTGANG["binnen"] = None
    if aanvraag.get("lichtmasten") and not moet_stoppen():
        begin("3D-lichtmasten")
        BOMEN_VOORTGANG["binnen"] = binnen
        try:
            totaal += tijd("3D-lichtmasten", lambda: _importeer(aanvraag, "lichtmasten"))
        finally:
            BOMEN_VOORTGANG["binnen"] = None
    if (aanvraag.get("lagen") or aanvraag.get("plan") or aanvraag.get("straatnamen")) and not moet_stoppen():
        with PlattegrondActief():
            if aanvraag.get("straatnamen") and not moet_stoppen():
                begin("Straatnamen")
                totaal += tijd("Straatnamen", lambda: _importeer(aanvraag, "straatnamen"))
            if aanvraag.get("plan"):
                begin("Bestemmingsplan")
                totaal += tijd("Bestemmingsplan", lambda: _importeer(aanvraag, "plan"))
            if aanvraag.get("lagen") and not moet_stoppen():
                begin("2D-lagen")
                t_lagen = time.time()
                blokken = blokken_2d((x_min, y_min, x_max, y_max))
                gedeeld = {}
                for n, bl in enumerate(blokken, 1):
                    if moet_stoppen():
                        print("\nGestopt op verzoek; wat al is gemaakt blijft staan.")
                        break
                    if len(blokken) > 1:
                        binnen(f"2D-lagen: blok {n} van {len(blokken)}", (n - 1) / len(blokken))
                        print(f"\n=== 2D-lagen, blok {n} van {len(blokken)} (x {bl[0]:.0f}-{bl[2]:.0f}, "
                              f"y {bl[1]:.0f}-{bl[3]:.0f}) ===")
                    totaal += _importeer(dict(aanvraag, xmin=bl[0], ymin=bl[1], xmax=bl[2], ymax=bl[3],
                                              _gedeeld=gedeeld, _blokken=len(blokken)), "lagen")
                JOB["fases"].append(["2D-lagen", round(time.time() - t_lagen, 1)])
    return totaal


def _importeer(aanvraag, deel="alles"):
    x_min, y_min = aanvraag["xmin"], aanvraag["ymin"]
    x_max, y_max = aanvraag["xmax"], aanvraag["ymax"]
    if (x_max - x_min) > MAX_ZIJDE or (y_max - y_min) > MAX_ZIJDE:
        raise ValueError(f"Gebied te groot, maximaal {MAX_ZIJDE} x {MAX_ZIJDE} meter.")
    if deel == "plan":
        return importeer_plan_uit_venster(
            aanvraag["plan"], (x_min, y_min, x_max, y_max), bool(aanvraag.get("planteksten", True)))
    if deel == "straatnamen":
        return importeer_straatnamen_uit_venster((x_min, y_min, x_max, y_max))
    if deel == "gebouwen":
        return importeer_gebouwen_uit_venster(
            (x_min, y_min, x_max, y_max), bool(aanvraag.get("gebouwenmateriaal", True)), aanvraag.get("hoogtemodus") == "nul",
            "gebouwen", bool(aanvraag.get("stijl3d")))
    if deel == "scheidingen":
        return importeer_gebouwen_uit_venster(
            (x_min, y_min, x_max, y_max), True, aanvraag.get("hoogtemodus") == "nul", "scheidingen")
    if deel == "bouwdelen":
        niveau = 0.0 if aanvraag.get("hoogtemodus") == "nul" else None            # bij vlak terrein staan de bouwdelen op 0 m
        return importeer_bouwdelen_uit_venster((x_min, y_min, x_max, y_max), niveau, bool(aanvraag.get("stijl3d")))
    if deel == "groen":
        niveau = 0.0 if aanvraag.get("hoogtemodus") == "nul" else None            # bij vlak terrein staan ze op 0 m
        return importeer_groen_uit_venster((x_min, y_min, x_max, y_max), aanvraag.get("groenobject", ""),
                                           aanvraag.get("groenbos", True), aanvraag.get("groenheesters", True), niveau, aanvraag.get("groenmaten"))
    if deel == "lichtmasten":
        niveau = 0.0 if aanvraag.get("hoogtemodus") == "nul" else None            # bij vlak terrein staan de lichtmasten op 0 m
        return importeer_lichtmasten_uit_venster((x_min, y_min, x_max, y_max), aanvraag.get("lichtobject", ""), niveau)
    if deel == "bomen":
        niveau = 0.0 if aanvraag.get("hoogtemodus") == "nul" else None            # bij vlak terrein staan de bomen op 0 m
        return importeer_bomen_uit_venster((x_min, y_min, x_max, y_max), aanvraag.get("boomobject", ""), niveau)
    if deel == "terrein":
        return importeer_terrein_uit_venster(
            (x_min, y_min, x_max, y_max), bool(aanvraag.get("terreinnaad", True)),
            aanvraag.get("terreinoverslaan", ""), aanvraag.get("terreinskirt"), aanvraag.get("terreindiepte"),
            bool(aanvraag.get("terreindekken", True)),
            ("eigen", 0.0) if aanvraag.get("hoogtemodus") == "nul" else None, aanvraag.get("terreinnaadmax"),
            bool(aanvraag.get("stijl3d")), aanvraag.get("terreinuitschieter"))
    if GEOREFERENTIE == "rd":
        midden_x = midden_y = 0
    else:
        midden_x = (x_min + x_max) / 2
        midden_y = (y_min + y_max) / 2
    alle_niveaus_gekozen = bool(aanvraag.get("alleniveaus"))
    pennen = aanvraag.get("pennen") or {}

    gedeeld = aanvraag.setdefault("_gedeeld", {})
    vulling = gedeeld.get("vulling")
    if not vulling:
        vulling = zoek_volle_vulling()
        if not vulling:
            vulling = STANDAARD_EFFEN_VULLING
            print("Geen effen vulling gevonden, de terugvaller wordt gebruikt.")
        gedeeld["vulling"] = vulling

    totaal = 0
    for sleutel in aanvraag.get("lagen") or []:
        bron, _, laag = sleutel.partition(":")
        if bron not in BRONNEN:
            print(f"{sleutel}: onbekende bron, overgeslagen")
            continue
        archicad_laag = f"{BRONNEN[bron]['voorvoegsel']}{laag}"

        pen = pennen.get(sleutel)
        if pen is not None and not (isinstance(pen, int) and 1 <= pen <= 255):
            print(f"{sleutel}: ongeldig pennummer {pen}, de standaardpen wordt gebruikt")
            pen = None

        try:
            features = haal_features(bron, laag, x_min, y_min, x_max, y_max)
        except Exception as fout:
            print(f"{sleutel}: ophalen mislukt: {fout}")
            continue

        if aanvraag.get("_blokken", 1) > 1:
            # een object op een blokgrens wordt door beide blokken opgehaald: elk object maar een keer tekenen
            gezien = gedeeld.setdefault("gezien", {}).setdefault(sleutel, set())
            nieuwe = []
            for f in features:
                fid = f.get("id") or hash(json.dumps(f.get("geometry"), sort_keys=True))
                if fid not in gezien:
                    gezien.add(fid)
                    nieuwe.append(f)
            features = nieuwe

        alle_niveaus = alle_niveaus_gekozen or (bron == "bgt" and laag in ALTIJD_ALLE_NIVEAUS)
        vlakken, lijnen = maak_elementen(features, midden_x, midden_y, alle_niveaus,
                                         id_voorvoegsel=(f"{bron}-{laag}-" if bron == "bgt" else None))

        perceel_labels = []
        if bron == "kad" and laag == "perceel" and aanvraag.get("perceelteksten", True) and BESCHIKBAAR["tekst"]:
            perceel_labels = perceel_teksten(features, midden_x, midden_y)

        # Kadaster: percelen zijn grenzen, dus tekenen we alleen de omtrek als lijn
        if bron == "kad":
            for vlak in vlakken:
                ringen = [vlak["coordinates"]]
                ringen += [g["polygonOutline"] for g in vlak.get("holes", [])]
                for ring in ringen:
                    lijnen.append({
                        "floorInd": 0,
                        "coordinates": ring + [dict(ring[0])],
                        "arcs": [],
                    })
            vlakken = []

        if not vlakken and not lijnen:
            print(f"{sleutel}: niets gevonden in dit gebied")
            continue

        laag_index = zorg_voor_laag(archicad_laag)
        if not aanvraag.get("forceer2d"):
            overgeslagen_v = overgeslagen_l = 0
            if vlakken:                                      # vullingen: op Element-ID
                if gedeeld.get("vlak_ids") is None:
                    try:
                        gedeeld["vlak_ids"] = bestaande_vlak_ids()
                    except Exception as fout:
                        gedeeld["vlak_ids"] = set()
                        print(f"De bestaande vullingen lezen mislukt ({fout}); dubbelen worden niet herkend.")
                bestaand_ids = gedeeld["vlak_ids"]
                nieuwe_v = [v for v in vlakken if not v.get("id") or v["id"] not in bestaand_ids]
                overgeslagen_v = len(vlakken) - len(nieuwe_v)
                bestaand_ids.update(v["id"] for v in nieuwe_v if v.get("id"))
                vlakken = nieuwe_v
            if lijnen:                                       # polylijnen: op geometrie
                sleutels = gedeeld.setdefault("lijn_sleutels", {})
                if laag_index not in sleutels:
                    try:
                        sleutels[laag_index] = bestaande_lijnsleutels(laag_index)
                    except Exception as fout:
                        sleutels[laag_index] = set()
                        print(f"De bestaande lijnen lezen mislukt ({fout}); dubbelen worden niet herkend.")
                gezien_l = sleutels[laag_index]
                nieuwe_l = []
                for lijn in lijnen:
                    sl = lijn_sleutel(lijn)
                    if sl not in gezien_l:
                        gezien_l.add(sl)
                        nieuwe_l.append(lijn)
                overgeslagen_l = len(lijnen) - len(nieuwe_l)
                lijnen = nieuwe_l
            if overgeslagen_v or overgeslagen_l:
                print(f"{sleutel}: {overgeslagen_v} vlakken en {overgeslagen_l} lijnen stonden al in het project en zijn overgeslagen.")
            if not vlakken and not lijnen and not perceel_labels:
                print(f"{sleutel}: niets nieuws om te tekenen")
                continue
        kleur = KLEUREN.get(laag) if bron == "bgt" else None
        gebruik_stijl = bool(aanvraag.get("stijl2d")) and bron == "bgt" and stijl is not None
        verfijnd = bool(aanvraag.get("verfijnd2d")) and bron == "bgt" and stijl is not None     # de vlakken over lagen per soort verdelen
        stijl_teller = Counter()
        deellagen = {}                                       # deellaag -> (Archicad-laagnaam, laagnummer)
        deel_teller = Counter()
        for vlak in vlakken:
            eig_ = vlak.pop("_eig", None)                    # de eigenschappen horen niet bij het element dat naar Archicad gaat
            kleur_v = kleur
            laag_v = laag_index
            if (gebruik_stijl or verfijnd) and eig_ is not None:
                st_ = stijl.kies(laag, eig_, "2d")
                if st_ and gebruik_stijl:
                    kleur_v = st_["kleur"]
                    stijl_teller[st_["naam"]] += 1
                if st_ and verfijnd and st_.get("deellaag"):
                    if st_["deellaag"] not in deellagen:
                        naam_dl = f"{archicad_laag}_{st_['deellaag']}"
                        deellagen[st_["deellaag"]] = (naam_dl, zorg_voor_laag(naam_dl))
                    laag_v = deellagen[st_["deellaag"]][1]
                    deel_teller[deellagen[st_["deellaag"]][0]] += 1
            vlak["layerIndex"] = laag_v
            vlak["contourPenIndex"] = pen if pen else CONTOURPEN
            if kleur_v:
                rood, groen, blauw = kleur_v
                vlak["foregroundColor"] = {
                    "red": rood / 255, "green": groen / 255, "blue": blauw / 255,
                }
                vlak["fillId"] = vulling
        if stijl_teller:
            print(f"   Kleur per soort ({laag}): " + ", ".join(f"{n} {c}" for n, c in stijl_teller.most_common(10)) +
                  (f"; de overige {len(vlakken) - sum(stijl_teller.values())} vlakken houden de laagkleur" if len(vlakken) > sum(stijl_teller.values()) else ""))
        if deel_teller:
            print(f"   Lagen per soort ({laag}): " + ", ".join(f"{n} {c}" for n, c in deel_teller.most_common(12)) +
                  (f"; de overige {len(vlakken) - sum(deel_teller.values())} vlakken staan op {archicad_laag}" if len(vlakken) > sum(deel_teller.values()) else ""))
        for lijn in lijnen:
            lijn["layerIndex"] = laag_index
            if pen:
                lijn["linePenIndex"] = pen

        v_ok, v_fout, v_zg = teken_vlakken(sleutel, vlakken) if vlakken else (0, 0, 0)
        l_ok, l_fout = teken_lijnen(sleutel, lijnen) if lijnen else (0, 0)

        tekst = f"{sleutel}: {v_ok} vlakken ({v_fout} mislukt"
        if v_zg:
            tekst += f", {v_zg} zonder gaten"
        tekst += f"), {l_ok} lijnen ({l_fout} mislukt), op laag {archicad_laag}"
        if pen:
            tekst += f", pen {pen}"
        print(tekst)
        totaal += v_ok + l_ok

        if perceel_labels:
            t_ok, t_fout = teken_teksten(PERCEELTEKSTLAAG, perceel_labels,
                                         PERCEELTEKST_HOOGTE, pen or PERCEELTEKSTPEN)
            print(f"{sleutel}: {t_ok} perceelnummers als tekst ({t_fout} mislukt), "
                  f"op laag {PERCEELTEKSTLAAG}")
            totaal += t_ok

    return totaal


# ----------------------------------------------------------------- Webpagina

PAGINA = """<!DOCTYPE html>
<html lang="nl"><head><meta charset="utf-8">
<title>PDOK Import</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/proj4js/2.9.2/proj4.js"></script>
<style>
 body{margin:0;font-family:sans-serif;display:flex;height:100vh}
 #paneel{width:340px;box-sizing:border-box;background:#f4f4f4;display:flex;flex-direction:column;overflow:hidden}
 #inhoud{flex:1 1 auto;min-height:0;overflow:auto;padding:12px 12px 4px;box-sizing:border-box}
 #map{flex:1}
 input[type=text]{width:100%;box-sizing:border-box;padding:6px}
 #plannaam{font-size:14px;margin:6px 0;word-break:break-all}
 button{margin-top:8px;padding:8px;width:100%}
 .compact{width:auto;flex:1 1 auto;margin:0;padding:3px 8px;font-size:12px}
 .bedien{display:flex;flex-direction:column;gap:6px;margin:0 0 6px}
 .bedien .rij{gap:6px;flex-wrap:wrap}
 .bedien input[type=text]{flex:1 1 auto;min-width:0;width:auto}
 .rij{display:flex;gap:8px}
 #lagen{font-size:14px}
 .groep{background:#fff;border:1px solid #ccc;padding:6px;margin:6px 0}
 .groepkop{display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:4px}
 .groepkop button{width:auto;margin:0 0 0 4px;padding:3px 8px;font-size:12px}
 .groeplijst{max-height:200px;overflow:auto}
 .laagrij{display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:2px}
 .pen{width:56px;padding:2px}
 #planinfo{font-size:13px;color:#555;margin:4px 0}
 .klein{font-size:12px;color:#555;margin:4px 0}
 #status{margin-top:6px;font-size:13px;white-space:pre-wrap;max-height:84px;overflow:auto}
 .kaart{background:#fff;border:1px solid #d3d3d3;border-radius:6px;padding:10px;margin:0 0 10px}
 .kaartkop{font-size:15px;font-weight:700;margin:0 0 6px}
 summary.kaartkop{cursor:pointer}
 .kaart .groep{margin:4px 0;border-color:#d3d3d3;border-radius:4px}
 .penkop{font-size:12px;color:#4f4f4f;text-align:right;padding-right:22px;margin:0 0 2px}
 .optie{display:block;margin:6px 0 0}
 .raster2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 12px;margin:8px 0}
 .sub{background:#f4f6f9;border:1px dashed #aab4c2;border-radius:4px;padding:6px 8px;margin:0 0 8px}
 .hoogterij{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin:0 0 6px}
 .segment{display:flex;border:1px solid #8a8a8a;border-radius:4px;overflow:hidden}
 .segment label{position:relative;margin:0}
 .segment input{position:absolute;opacity:0;width:0;height:0}
 .segment span{display:block;padding:6px 10px;background:#fafafa;cursor:pointer;font-size:13px;white-space:nowrap}
 .segment label + label span{border-left:1px solid #8a8a8a}
 .segment input:checked + span{background:#1f4e8c;color:#fff;font-weight:600}
 .segment input:focus-visible + span{outline:2px solid #1f4e8c;outline-offset:-2px}
 button.primair{background:#1f4e8c;border:1px solid #1f4e8c;color:#fff;font-weight:700;border-radius:4px}
 button.primair:disabled{background:#8da3c0;border-color:#8da3c0}
 button.accent{background:#e8f0fa;border:1px solid #1f4e8c;color:#163a69;font-weight:600}
 #importeer{padding:12px;font-size:16px}
 #actie{flex:0 0 auto;background:#f4f4f4;border-top:1px solid #c4c4c4;box-shadow:0 -3px 6px rgba(0,0,0,.08);padding:8px 12px 10px;z-index:4}
 #actie button{margin-top:0}
 details.groep>summary.groepkop{cursor:pointer;list-style:none;flex-wrap:nowrap}
 details.groep>summary.groepkop>span:last-child{flex:0 0 auto;white-space:nowrap}
 details.groep>summary.groepkop>b{min-width:0}
 details.groep>summary.groepkop::-webkit-details-marker{display:none}
 details.groep>summary.groepkop>b::before{content:"\\25B6  ";font-size:11px}
 details.groep[open]>summary.groepkop>b::before{content:"\\25BC  "}
 details.groep[open]>summary.groepkop{margin-bottom:4px}
 .groentabel{width:100%;font-size:12.5px;border-collapse:collapse;margin-top:4px}
 .groentabel th{color:#555;text-align:left;font-weight:600}
 .groentabel td,.groentabel th{padding:2px 4px 2px 0}
 .groentabel input[type=text]{width:46px;padding:3px;text-align:right}
 details.uitleg summary,#geavanceerd3d summary{cursor:pointer;color:#163a69;font-size:12.5px;margin:4px 0}
</style></head><body>
<div id="paneel">
<div id="inhoud">
 <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px">
  <img src="/logo.png" alt="Ingenium - partner in bouwtechniek" title="Ingenium - partner in bouwtechniek" style="height:26px;width:auto;display:block">
  <span><button id="kleiner" title="Kleinere tekst in dit paneel" style="width:auto;margin:0;padding:1px 8px">A-</button> <button id="groter" title="Grotere tekst in dit paneel" style="width:auto;margin:0;padding:1px 8px">A+</button></span>
 </div>
 <div id="updatemelding" class="klein" style="display:none;background:#fff3cd;border:1px solid #e0c36a;padding:4px 6px;margin:0 0 6px"></div>
 <h3 style="margin:6px 0 8px">PDOK Import</h3>

 <div class="kaart">
  <div class="bedien" style="margin:0">
   <div class="rij">
    <input type="text" id="adres" placeholder="Zoek een adres...">
    <button id="zoek" class="compact">Zoeken</button>
   </div>
   <div class="rij">
    <button id="heelnl" class="compact" title="Toon heel Nederland">Uitzoomen</button>
    <button id="teken" class="compact accent" title="Teken het importgebied door een rechthoek over de kaart te slepen">Gebied tekenen</button>
    <button id="extern" class="compact" style="display:none" title="Open deze kaart in je gewone browser, bijvoorbeeld om een bestand te kiezen">In browser</button>
   </div>
  </div>
  <div id="gebiedinfo" class="klein">Nog geen gebied gekozen.</div>
  <details class="uitleg"><summary>Uitleg gebied tekenen</summary>
   <p class="klein">Klik op <b>Gebied tekenen</b> en sleep een rechthoek over de kaart, of houd <b>Shift</b> ingedrukt
   en sleep. Zonder dat verschuift slepen de kaart. Maximaal __MAX_ZIJDE__ x __MAX_ZIJDE__ m; een gebied groter dan 600 m wordt
   in blokken verwerkt. <b>Esc</b> annuleert.</p>
  </details>
 </div>

 <div class="kaart">
  <div class="kaartkop">2D &middot; BGT en Kadaster</div>
  <div class="klein" style="margin:0 0 4px">Pen: leeg = standaard</div>
  <div id="lagen">Lagen laden...</div>
  <label class="optie"><input type="checkbox" id="straatnamen"> Straatnamen als tekst</label>
  <label class="optie"><input type="checkbox" id="alleniveaus"> Ook viaducten en tunnels (boven en onder maaiveld)</label>
 </div>

 <div class="kaart">
  <div class="kaartkop">3D &middot; PDOK 3D Basisvoorziening</div>
  <div class="hoogterij">
   <div><b>Hoogtes</b><div class="klein" style="margin:0">geldt voor terrein, gebouwen en bomen</div></div>
   <div class="segment" role="radiogroup" aria-label="Hoogtes">
    <label><input type="radio" name="hoogte" id="hoogte_bron" value="bron" checked><span title="De hoogtes in NAP zoals de 3D Basisvoorziening ze geeft">Volgens NAP</span></label>
    <label><input type="radio" name="hoogte" id="hoogte_nul" value="nul"><span title="Vlak: de bovenkant van het terrein en de onderkant van gebouwen en bomen op 0 m">Vlak (0 m)</span></label>
   </div>
  </div>
  <div class="raster2">
   <label><input type="checkbox" id="drie_gebouwen"> Gebouwen</label>
   <label><input type="checkbox" id="drie_terrein"> Terrein</label>
   <label><input type="checkbox" id="drie_scheidingen"> Scheidingen</label>
   <label><input type="checkbox" id="drie_bomen"> Bomen</label>
   <label><input type="checkbox" id="drie_lichtmasten"> Lichtmasten</label>
   <label><input type="checkbox" id="drie_bouwdelen" title="Overig bouwwerk en gebouwinstallatie uit de BGT: overkappingen, open loodsen, luifels, schuren, tanks, bordessen. De BGT heeft hiervoor geen hoogte; de hoogte per soort staat als aanname in de stijltabel."> Overige bouwdelen</label>
   <label title="Bomen en heesters verdeeld over de groenvlakken (bos, bosplantsoen, heesters), op eigen lagen"><input type="checkbox" id="drie_groen"> Groenvlakken</label>
  </div>
  <div id="sub3d" class="sub" style="display:none">
   <div id="sub_bomen" style="display:none">
    <div class="klein" style="margin:4px 0 2px">Bomen: bibliotheekobject</div>
    <div style="position:relative">
     <input type="text" id="drie_boomobject" value="Boom stedenbouw 02" placeholder="Zoek een bibliotheekobject, bijvoorbeeld boom" autocomplete="off">
     <div id="boomlijst" style="display:none;position:absolute;left:0;right:0;z-index:30;max-height:190px;overflow:auto;background:#fff;border:1px solid #888;box-shadow:0 3px 8px rgba(0,0,0,.3)"></div>
    </div>
    <div id="boomstatus" class="klein" style="margin:2px 0 2px"></div>
   </div>
   <div id="sub_groen" style="display:none">
    <div class="klein" style="margin:4px 0 2px">Groenvlakken: bibliotheekobject</div>
    <div style="position:relative">
     <input type="text" id="drie_groenobject" value="Boom stedenbouw 02" placeholder="Zoek een bibliotheekobject, bijvoorbeeld boom" autocomplete="off">
     <div id="groenlijst" style="display:none;position:absolute;left:0;right:0;z-index:30;max-height:190px;overflow:auto;background:#fff;border:1px solid #888;box-shadow:0 3px 8px rgba(0,0,0,.3)"></div>
    </div>
    <div id="groenstatus" class="klein" style="margin:2px 0 2px"></div>
    <table class="groentabel">
     <tr><th></th><th title="Minimale afstand tussen de objecten, in meter">afstand</th><th title="Doorsnede van de kroon, in meter">kroon</th><th title="Hoogte, in meter">hoogte</th></tr>
     <tr><td><label><input type="checkbox" id="drie_groen_bos" checked> Bos en bosplantsoen</label></td>
      <td><input type="text" id="groen_bos_afstand" value="5,5"></td><td><input type="text" id="groen_bos_kroon" value="6"></td><td><input type="text" id="groen_bos_hoogte" value="10"></td></tr>
     <tr><td><label><input type="checkbox" id="drie_groen_heesters" checked> Heesters</label></td>
      <td><input type="text" id="groen_heesters_afstand" value="2"></td><td><input type="text" id="groen_heesters_kroon" value="2"></td><td><input type="text" id="groen_heesters_hoogte" value="1,5"></td></tr>
    </table>
    <div class="klein" style="margin:0">Maten in meter.</div>
   </div>
   <div id="sub_lichtmasten" style="display:none">
    <div class="klein" style="margin:4px 0 2px">Lichtmasten: lamp uit de bibliotheek</div>
    <div style="position:relative">
     <input type="text" id="drie_lichtobject" value="Lantaarnpaal 04" placeholder="Zoek een lamp, bijvoorbeeld lantaarn" autocomplete="off">
     <div id="lamplijst" style="display:none;position:absolute;left:0;right:0;z-index:30;max-height:190px;overflow:auto;background:#fff;border:1px solid #888;box-shadow:0 3px 8px rgba(0,0,0,.3)"></div>
    </div>
    <div id="lampstatus" class="klein" style="margin:2px 0 2px"></div>
   </div>
  </div>
  <details id="geavanceerd3d">
   <summary>Geavanceerd (onderkant, naden)</summary>
   <div class="rij" style="margin:6px 0;align-items:center">
    <label class="klein" for="drie_skirt" style="flex:0 0 auto">Onderkant:</label>
    <select id="drie_skirt" style="flex:1 1 auto;min-width:0"><option value="volume" selected>als volume (massief)</option><option value="zijvlakken">met zijvlakken</option><option value="oppervlak">alleen het bovenvlak</option></select>
    <input type="text" id="drie_diepte" value="1" title="Diepte van de onderkant onder het laagste punt, in meter" style="flex:0 0 52px;width:52px"> <span class="klein">m</span>
   </div>
   <label class="klein" style="display:block;margin:2px 0">Uitschieters: hoekpunten die meer dan <input type="text" id="drie_uitschieter" value="30" title="Een hoekpunt van het terrein dat meer dan dit (in centimeters) afwijkt van al zijn buren, en waarvan alle buren aan dezelfde kant liggen, wordt gelijkgetrokken met zijn buren. Echte stappen (een stoeprand, kade of verhoogde weg) blijven staan. 0 = uit." style="width:40px"> cm afwijken van hun buren gladstrijken (0 = uit)</label>
   <label class="klein" style="display:block;margin:2px 0">Naden: hoogteverschillen tot <input type="text" id="drie_naadmax" value="10" title="Meshes die elkaar raken, worden op hun rand gelijk gemaakt als het hoogteverschil kleiner is dan dit (in centimeters). Een groter verschil blijft zoals in de bron (een stoeprand, kade of talud)." style="width:40px"> cm gelijktrekken; grotere stappen blijven zoals in de bron</label>
  </details>
  <div class="klein">Eerste keer ophalen kan een minuut duren.</div>
 </div>

 <div class="kaart">
  <div class="kaartkop">Bestemmingsplan</div>
  <input type="file" id="planbestand" accept=".gml,.xml,.zip" style="display:none">
  <div class="rij">
   <button id="planknop" style="margin:0">Kies gml-bestand...</button>
   <button id="planwis" style="margin:0">Wissen</button>
  </div>
  <div id="plannaam">Geen plan gekozen.</div>
  <label class="optie"><input type="checkbox" id="planteksten" checked disabled> Maatvoering (bouwhoogte e.d.) als tekst</label>
  <div id="planinfo"></div>
 </div>

 <details id="hulp" class="kaart">
  <summary class="kaartkop">Hulpmiddelen en instellingen</summary>
  <div class="klein" style="margin:6px 0 2px">Meten (verandert niets)</div>
  <div class="rij" style="margin:0 0 6px;flex-wrap:wrap">
   <button id="drie_controle" class="compact" title="Vergelijkt het terrein in Archicad met de bron voor het getekende gebied en meldt wat ontbreekt">Terreincontrole</button>
   <button id="drie_kwaliteit" class="compact" title="Meet voor het getekende gebied hoe goed het terrein in Archicad bij de bron past: hoogte, gaten, overlap en de kwaliteit van de driehoeken (verandert niets)">Meshkwaliteit meten</button>
   <button id="drie_scheidingen_meten" class="compact" title="Meet voor het getekende gebied hoe de scheidingen (muren, hekken) op het terrein staan en op elkaar aansluiten, volgens de bron (verandert niets)">Scheidingen meten</button>
   <button id="drie_soorten" class="compact" title="Telt voor het getekende gebied welke combinaties van BGT-eigenschappen (functie, fysiek voorkomen, plus-fysiek voorkomen) er in de 2D- en de 3D-bron voorkomen, met aantallen en oppervlakte (verandert niets)">Soorten meten</button>
  </div>
  <div class="klein" style="margin:6px 0 2px">Opruimen</div>
  <div class="rij" style="margin:0 0 6px">
   <button id="drie_wis" class="compact" title="Verwijdert alle meshes op de PDOK-terreinlagen (Ongedaan maken in Archicad brengt ze terug)">Terrein wissen</button>
  </div>
  <div class="klein" style="margin:6px 0 2px">Stijlen (kleuren per soort)</div>
  <div class="rij" style="margin:0 0 6px;flex-wrap:wrap">
   <button id="stijl_open" class="compact" title="Opent het bestand met de kleuren per soort (wordt aangemaakt als het er nog niet is) in je teksteditor">Stijlbestand openen</button>
   <button id="stijl_bijwerken" class="compact" title="Vult je stijlbestand aan met nieuwe regels en deellagen uit de standaardtabel, zonder je eigen kleuren te veranderen (er komt een kopie stijlen.json.bak)">Stijlbestand bijwerken</button>
   <button id="stijl_herstel" class="compact" title="Verwijdert je eigen stijlbestand: daarna geldt weer de standaardtabel">Standaardstijlen herstellen</button>
  </div>
  <pre id="drie_uit" class="klein" style="display:none;white-space:pre-wrap;max-height:260px;overflow:auto;background:#fff;border:1px solid #ccc;padding:6px;margin:0 0 6px"></pre>
  <label class="klein" style="display:block;margin:8px 0 2px"><input type="checkbox" id="updatecontrole" checked> Bij het starten controleren op een nieuwe versie (via github.com; er wordt niets van jou verstuurd)</label>
  <div class="klein"><a href="/test">Diagnose</a> &middot; <a href="#" id="resetinstellingen" title="Zet alle keuzes terug naar de standaardwaarden">Standaardinstellingen herstellen</a></div>
 </details>
 <div class="klein" style="margin:0 0 8px">versie __VERSIE__</div>
</div>
 <div id="actie">
  <button id="importeer" class="primair">Importeren in Archicad</button>
  <div id="status"></div>
  <progress id="balk" max="100" value="0" style="width:100%;display:none"></progress>
  <div id="timer" class="klein" style="display:none;margin:2px 0"></div>
  <button id="stop" style="display:none">Stop de import</button>
 </div>
</div>
<div id="map"></div>
<script>
proj4.defs('EPSG:28992','+proj=sterea +lat_0=52.15616055555555 +lon_0=5.38763888888889 +k=0.9999079 +x_0=155000 +y_0=463000 +ellps=bessel +towgs84=565.417,50.3319,465.552,-0.398957,0.343988,-1.8774,4.0725 +units=m +no_defs');
const naarRD = ll => proj4('EPSG:4326','EPSG:28992',[ll.lng, ll.lat]);
const naarLL = xy => { const p = proj4('EPSG:28992','EPSG:4326',xy); return [p[1], p[0]]; };

const NEDERLAND = [[50.70, 3.20], [53.60, 7.30]];      // zuidwest en noordoost van Nederland
const map = L.map('map', {boxZoom: false}).fitBounds(NEDERLAND);
L.tileLayer('https://service.pdok.nl/brt/achtergrondkaart/wmts/v2_0/standaard/EPSG:3857/{z}/{x}/{y}.png',
  {maxZoom: 19, attribution: 'Kaartgegevens &copy; Kadaster'}).addTo(map);

let hoeken = [], vlak = null, gebied = null, planvlak = null, planToken = '';
const status = document.getElementById('status');
const gebiedInfo = document.getElementById('gebiedinfo');
const doos = document.getElementById('lagen');
const planBestand = document.getElementById('planbestand');
const planNaam = document.getElementById('plannaam');
const MAX_PLAN_MB = __MAX_PLAN_MB__;
const POLL_MS = 1500;
if (location.search.indexOf('palet=1') >= 0) {                  // we draaien in het Archicad-palet
  const eb = document.getElementById('extern');
  eb.style.display = 'block';
  eb.onclick = () => fetch('/extern');
}
// De tekstgrootte van het paneel (niet van de kaart): in het palet standaard iets kleiner, en met A- en A+ te kiezen.
let schaal = location.search.indexOf('palet=1') >= 0 ? 0.8 : 1.0;
try { const o = parseFloat(localStorage.getItem('pdok_schaal')); if (o >= 0.5 && o <= 1.6) schaal = o; } catch (e) {}
function zetSchaal(s) {
  schaal = Math.max(0.5, Math.min(1.6, Math.round(s * 100) / 100));
  document.getElementById('paneel').style.zoom = schaal;
  try { localStorage.setItem('pdok_schaal', String(schaal)); } catch (e) {}
}
zetSchaal(schaal);
document.getElementById('kleiner').onclick = () => zetSchaal(schaal - 0.1);
document.getElementById('groter').onclick = () => zetSchaal(schaal + 0.1);
const BESCHIKBAAR = __BESCHIKBAAR__;
// Het zoekvak bij de bomen en de lichtmasten: zoekt in de geladen bibliotheken van Archicad terwijl je typt.
function maakZoekvak(invoer, lijstEl, statusEl) {
  let volgnr = 0, timer = null;
  async function zoek(vraag, stil) {                                // stil: alleen de status bijwerken, de lijst niet openen (bij het laden)
    const nr = ++volgnr;
    let d;
    try { d = await (await fetch('/bibliotheek?q=' + encodeURIComponent(vraag))).json(); }
    catch (e) { statusEl.textContent = 'De bibliotheek kon niet worden opgehaald.'; statusEl.style.color = '#b00020'; return; }
    if (nr !== volgnr) return;                                    // een nieuwere zoekopdracht is al gestart
    lijstEl.innerHTML = '';
    if (!d.beschikbaar) {
      lijstEl.style.display = 'none';
      statusEl.textContent = 'De bibliotheek kon niet worden gelezen (is de add-on bijgewerkt?). Typ de naam zelf in.';
      statusEl.style.color = '#b00020'; return;
    }
    d.resultaten.forEach(naam => {
      const it = document.createElement('div');
      it.textContent = naam; it.style.cssText = 'padding:3px 6px;cursor:pointer;font-size:12px;border-bottom:1px solid #eee';
      it.onmousedown = ev => { if (ev && ev.preventDefault) ev.preventDefault(); invoer.value = naam; lijstEl.style.display = 'none';
                               statusEl.textContent = 'Gekozen: ' + naam; statusEl.style.color = '#2e7d32'; };
      lijstEl.appendChild(it);
    });
    lijstEl.style.display = (!stil && d.resultaten.length) ? 'block' : 'none';
    const vraagLeeg = !String(vraag).trim();
    statusEl.textContent = d.exact ? 'Dit object staat in de bibliotheek.' : vraagLeeg ? d.aantal_totaal.toLocaleString('nl-NL') + ' objecten in de bibliotheek'
      : d.aantal ? d.aantal.toLocaleString('nl-NL') + ' gevonden (van ' + d.aantal_totaal.toLocaleString('nl-NL') + ' objecten); kies er een'
      : 'Geen bibliotheekobject gevonden met deze naam.';
    statusEl.style.color = d.exact ? '#2e7d32' : (!vraagLeeg && !d.aantal ? '#b00020' : '#555');
  }
  invoer.oninput = () => { clearTimeout(timer); timer = setTimeout(() => zoek(invoer.value), 200); };
  invoer.onfocus = () => zoek(invoer.value);
  invoer.onblur = () => setTimeout(() => { lijstEl.style.display = 'none'; }, 150);
  invoer.onkeydown = ev => { if (ev && ev.key === 'Escape') lijstEl.style.display = 'none'; };
  return zoek;
}
const boomInvoer = document.getElementById('drie_boomobject'), boomLijst = document.getElementById('boomlijst'), boomStatus = document.getElementById('boomstatus');
const zoekBoom = maakZoekvak(boomInvoer, boomLijst, boomStatus);
function boomZoek(vraag) { return zoekBoom(vraag, true); }
const lampInvoer = document.getElementById('drie_lichtobject'), lampLijst = document.getElementById('lamplijst'), lampStatus = document.getElementById('lampstatus');
const zoekLamp = maakZoekvak(lampInvoer, lampLijst, lampStatus);
function lampZoek(vraag) { return zoekLamp(vraag, true); }
const groenInvoer = document.getElementById('drie_groenobject'), groenLijst = document.getElementById('groenlijst'), groenStatus = document.getElementById('groenstatus');
const zoekGroen = maakZoekvak(groenInvoer, groenLijst, groenStatus);
function groenZoek(vraag) { return zoekGroen(vraag, true); }
boomZoek(boomInvoer.value);                                       // meteen controleren of de standaardnamen bestaan
lampZoek(lampInvoer.value);
groenZoek(groenInvoer.value);
// De timer: hoe lang de import duurt, en daarna hoe lang elk onderdeel kostte.
const timerEl = document.getElementById('timer');
let timerTik = null, timerT0 = 0;
const duurTekst = sec => { sec = Math.max(0, Math.round(sec)); const u = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  return (u ? u + ':' + String(m).padStart(2, '0') : String(m)) + ':' + String(s).padStart(2, '0'); };
function timerStop() { if (timerTik) { clearInterval(timerTik); timerTik = null; } }
function timerStart() {
  timerStop(); timerT0 = Date.now(); timerEl.style.display = 'block'; timerEl.textContent = 'Verstreken: 0:00';
  timerTik = setInterval(() => { timerEl.textContent = 'Verstreken: ' + duurTekst((Date.now() - timerT0) / 1000); }, 1000);
}
function timerKlaar(v) {
  timerStop();
  const totaal = (typeof v.verstreken === 'number') ? v.verstreken : (Date.now() - timerT0) / 1000;
  const fases = (v.fases || []).map(f => f[0] + ' ' + duurTekst(f[1])).join(' \u00b7 ');
  timerEl.textContent = (v.status === 'fout' ? 'Duur tot de fout: ' : v.status === 'gestopt' ? 'Gestopt na ' : 'Klaar in ') + duurTekst(totaal) + (fases ? '  (' + fases + ')' : '');
}
// De hulpmiddelen voor het terrein (controle en wissen).
async function terreinActie(pad, gebiedNodig) {
  const uit = document.getElementById('drie_uit');
  if (gebiedNodig && !gebied) { status.textContent = 'Teken eerst een gebied voor de terreincontrole.'; return; }
  uit.style.display = 'block'; uit.textContent = 'Bezig...';
  try {
    const r = await fetch(pad, {method: 'POST', body: JSON.stringify(gebied || {})});
    const d = await r.json(); uit.textContent = d.tekst || JSON.stringify(d);
  } catch (e) { uit.textContent = 'Mislukt: ' + e; }
}
const controleKnop = document.getElementById('drie_controle'), wisKnop = document.getElementById('drie_wis'), kwaliteitKnop = document.getElementById('drie_kwaliteit');
if (kwaliteitKnop) kwaliteitKnop.onclick = () => terreinActie('/terreinkwaliteit', true);
const scheidingKnop = document.getElementById('drie_scheidingen_meten');
if (scheidingKnop) scheidingKnop.onclick = () => terreinActie('/scheidingencontrole', true);
document.getElementById('stijl_open').onclick = async () => {
  try { const d = await (await fetch('/stijlenopenen')).json(); status.textContent = d.pad ? 'Stijlbestand geopend: ' + d.pad : 'Het stijlbestand kon niet worden geopend.'; }
  catch (e) { status.textContent = 'Het stijlbestand kon niet worden geopend.'; }
};
document.getElementById('stijl_bijwerken').onclick = async () => {
  try {
    const d = await (await fetch('/stijlenbijwerken', {method: 'POST', body: '{}'})).json();
    status.textContent = d.fout ? 'Bijwerken mislukt: ' + d.fout : (d.nieuw ? 'Er was nog geen stijlbestand; het is aangemaakt met de standaardtabel.' : 'Stijlbestand bijgewerkt: ' + d.toegevoegd + ' regels toegevoegd, ' + d.aangevuld + ' regels kregen een deellaag.');
  } catch (e) { status.textContent = 'Bijwerken mislukt.'; }
};
document.getElementById('stijl_herstel').onclick = async () => {
  try { await fetch('/stijlenherstel', {method: 'POST', body: '{}'}); status.textContent = 'De standaardstijlen gelden weer (je eigen stijlbestand is verwijderd).'; }
  catch (e) { status.textContent = 'Herstellen mislukt.'; }
};
const soortenKnop = document.getElementById('drie_soorten');
if (soortenKnop) soortenKnop.onclick = () => terreinActie('/soortenmeten', true);
if (controleKnop) controleKnop.onclick = () => terreinActie('/terreincontrole', true);
if (wisKnop) wisKnop.onclick = () => {
  if (!wisKnop.dataset.klaar) {                      // eerst een tweede klik: wissen kan niet per ongeluk
    wisKnop.dataset.klaar = '1'; wisKnop.textContent = 'Klik nogmaals om te wissen';
    setTimeout(() => { delete wisKnop.dataset.klaar; wisKnop.textContent = 'Terrein wissen'; }, 5000);
    return;
  }
  delete wisKnop.dataset.klaar; wisKnop.textContent = 'Terrein wissen';
  terreinActie('/terreinwissen', false);
};
function nogNiet(ids) {                                          // een onderdeel dat de add-on nog niet kan
  ids.forEach(id => {
    const e = document.getElementById(id); if (!e) return;
    if (e.type === 'checkbox') e.checked = false;
    e.disabled = true; e.dataset.nietbeschikbaar = '1';
    const l = e.closest ? e.closest('label') : null;
    if (l && !l.dataset.nogniet) { l.dataset.nogniet = '1'; l.style.opacity = '0.5'; l.appendChild(document.createTextNode(' (nog niet beschikbaar in de add-on)')); }
  });
}
if (!BESCHIKBAAR.gebouwen) nogNiet(['drie_gebouwen']);
if (!BESCHIKBAAR.terrein) nogNiet(['drie_terrein', 'drie_skirt', 'drie_diepte', 'drie_naadmax', 'drie_uitschieter', 'drie_controle', 'drie_wis', 'drie_kwaliteit', 'drie_scheidingen_meten', 'drie_soorten']);
if (!BESCHIKBAAR.tekst) nogNiet(['planteksten']);
if (!BESCHIKBAAR.lichtmasten) nogNiet(['drie_lichtmasten', 'drie_lichtobject']);
if (!BESCHIKBAAR.groen) nogNiet(['drie_groen', 'drie_groenobject', 'drie_groen_bos', 'drie_groen_heesters', 'groen_bos_afstand', 'groen_bos_kroon', 'groen_bos_hoogte', 'groen_heesters_afstand', 'groen_heesters_kroon', 'groen_heesters_hoogte']);
if (!BESCHIKBAAR.bouwdelen) nogNiet(['drie_bouwdelen']);
// Subopties verschijnen pas als het vinkje erboven aan staat; de maatvoering van het plan kan pas als er een plan is gekozen.
function werkSubopties() {
  const b = document.getElementById('drie_bomen').checked, l = document.getElementById('drie_lichtmasten').checked, g = document.getElementById('drie_groen').checked;
  document.getElementById('sub_bomen').style.display = b ? 'block' : 'none';
  document.getElementById('sub_groen').style.display = g ? 'block' : 'none';
  document.getElementById('sub_lichtmasten').style.display = l ? 'block' : 'none';
  document.getElementById('sub3d').style.display = (b || l || g) ? 'block' : 'none';
}
['drie_bomen', 'drie_lichtmasten', 'drie_groen'].forEach(id => document.getElementById(id).addEventListener('change', werkSubopties));
function zetPlanTeksten() {
  const e = document.getElementById('planteksten');
  e.disabled = !planToken || e.dataset.nietbeschikbaar === '1';
  const l = e.closest ? e.closest('label') : null;
  if (l) l.style.opacity = e.disabled ? '0.55' : '1';
}
werkSubopties(); zetPlanTeksten();
const MAX_ZIJDE = __MAX_ZIJDE__;
const planInfo = document.getElementById('planinfo');
const vinkjes = () => [...doos.querySelectorAll('input.laagvink')];

// Het BGT-blok is ingeklapt: de kopregel laat zien hoeveel lagen er aan staan.
function werkBgtNota() {
  const g = document.getElementById('bgtgroep'), n = document.getElementById('bgtnota');
  if (!g || !n) return;
  const v = [...g.querySelectorAll('input.laagvink')], aan = v.filter(x => x.checked).length;
  n.textContent = aan === v.length ? ' (alle lagen aan)' : ' (' + aan + ' van ' + v.length + ' aan)';
}
doos.addEventListener('change', werkBgtNota);

const groepVinkjes = d => [...d.querySelectorAll('input[type=checkbox]')];

fetch('/lagen').then(r => r.json()).then(lijst => {
  doos.innerHTML = '';
  const groepen = {};
  lijst.forEach(l => {
    const sleutel = l.bron || 'overig';
    if (!groepen[sleutel]) {
      const inklapbaar = (sleutel === 'bgt');             // alleen het BGT-blok klapt in; standaard dicht (alle lagen staan aan)
      const groep = document.createElement(inklapbaar ? 'details' : 'div');
      groep.className = 'groep';
      const kop = document.createElement(inklapbaar ? 'summary' : 'div');
      kop.className = 'groepkop';
      const titel = document.createElement('b');
      titel.textContent = l.bronnaam || sleutel;
      if (inklapbaar) {
        const nota = document.createElement('span');
        nota.className = 'klein'; nota.style.fontWeight = '400'; nota.id = 'bgtnota';
        titel.appendChild(nota);
        groep.id = 'bgtgroep';
      }
      const knoppen = document.createElement('span');
      const aan = document.createElement('button');
      aan.textContent = 'Alles aan';
      const uit = document.createElement('button');
      uit.textContent = 'Alles uit';
      knoppen.appendChild(aan);
      knoppen.appendChild(uit);
      kop.appendChild(titel);
      kop.appendChild(knoppen);
      const inhoud = document.createElement('div');
      inhoud.className = 'groeplijst';
      groep.appendChild(kop);
      groep.appendChild(inhoud);
      if (sleutel === 'kad') {
        const extra = document.createElement('label');
        const vink = document.createElement('input');
        vink.type = 'checkbox';
        vink.id = 'perceelteksten';
        vink.checked = true;
        extra.appendChild(vink);
        extra.appendChild(document.createTextNode(' Perceelnummers als tekst'));
        groep.appendChild(extra);
      }
      doos.appendChild(groep);
      aan.onclick = e => { e.preventDefault(); e.stopPropagation(); groepVinkjes(inhoud).forEach(v => v.checked = true); werkBgtNota(); };     // preventDefault: de knop staat in de klapkop
      uit.onclick = e => { e.preventDefault(); e.stopPropagation(); groepVinkjes(inhoud).forEach(v => v.checked = false); werkBgtNota(); };
      groepen[sleutel] = inhoud;
    }
    const rij = document.createElement('div');
    rij.className = 'laagrij';
    const lab = document.createElement('label');
    const inp = document.createElement('input');
    inp.type = 'checkbox'; inp.className = 'laagvink'; inp.value = l.id; inp.checked = l.aan;
    lab.appendChild(inp);
    lab.appendChild(document.createTextNode(' ' + (l.naam || l.title)));
    const pen = document.createElement('input');
    pen.type = 'number'; pen.min = 1; pen.max = 255; pen.className = 'pen';
    pen.placeholder = 'pen'; pen.title = 'Pennummer (leeg = standaard)';
    pen.dataset.laag = l.id;
    if (l.pen) pen.value = l.pen;
    rij.appendChild(lab);
    rij.appendChild(pen);
    groepen[sleutel].appendChild(rij);
  });
  werkBgtNota();
  instellingen().then(o => { pasLagenToe(o); werkBgtNota(); });                                // de onthouden vinkjes en pennen terugzetten
}).catch(e => { doos.textContent = 'Lagen laden mislukt: ' + e; });

function wisPlan() {
  planToken = ''; zetPlanTeksten();
  planBestand.value = '';
  planNaam.textContent = 'Geen plan gekozen.';
  planInfo.textContent = '';
  if (planvlak) { map.removeLayer(planvlak); planvlak = null; }
}
document.getElementById('planknop').onclick = () => planBestand.click();
document.getElementById('planwis').onclick = wisPlan;

planBestand.onchange = async () => {
  const f = planBestand.files[0];
  if (!f) return;
  planToken = ''; zetPlanTeksten();
  if (planvlak) { map.removeLayer(planvlak); planvlak = null; }
  planNaam.textContent = f.name;
  if (f.size > MAX_PLAN_MB * 1024 * 1024) {
    planInfo.textContent = 'Dit bestand is groter dan ' + MAX_PLAN_MB + ' MB en wordt niet ingelezen.';
    return;
  }
  planInfo.textContent = 'Bestand wordt ingelezen...';
  try {
    const r = await fetch('/planupload?naam=' + encodeURIComponent(f.name), {method: 'POST', body: f});
    const d = await r.json();
    if (d.fout) { planInfo.textContent = d.fout; return; }
    planToken = d.token; zetPlanTeksten();
    const rand = [[d.xmin, d.ymin],[d.xmax, d.ymin],[d.xmax, d.ymax],[d.xmin, d.ymax]].map(naarLL);
    planvlak = L.polygon(rand, {color: '#0066cc', dashArray: '6 6', fill: false}).addTo(map);
    map.fitBounds(planvlak.getBounds());
    planInfo.textContent = (d.titel || '') + (d.datum ? ' (' + d.datum + ')' : '') +
      '. Alleen het gebied dat je op de kaart kiest wordt geimporteerd.' +
      (d.opmerking ? ' ' + d.opmerking : '');
  } catch (e) { planInfo.textContent = 'Bestand inlezen mislukt: ' + e; }
};


// Het importgebied tekenen door te slepen: met de knop "Gebied tekenen", of met Shift ingedrukt.
let tekenmodus = false, slepen = null;
const tekenknop = document.getElementById('teken');
function zetTekenmodus(aan) {
  tekenmodus = aan;
  tekenknop.textContent = aan ? 'Sleep een rechthoek over de kaart...' : 'Gebied tekenen';
  map.getContainer().style.cursor = aan ? 'crosshair' : '';
  if (aan) map.dragging.disable(); else map.dragging.enable();
}
function rechthoekRD(a, b) {
  return {xmin: Math.min(a[0], b[0]), ymin: Math.min(a[1], b[1]), xmax: Math.max(a[0], b[0]), ymax: Math.max(a[1], b[1])};
}
function toonGebied(g) {
  const rand = [[g.xmin, g.ymin],[g.xmax, g.ymin],[g.xmax, g.ymax],[g.xmin, g.ymax]].map(naarLL);
  if (vlak) vlak.setLatLngs(rand); else vlak = L.polygon(rand, {color: '#e60000'}).addTo(map);
}
function gebiedTekst(g) {
  const b = g.xmax - g.xmin, h = g.ymax - g.ymin;
  let t = 'Gebied: ' + Math.round(b) + ' x ' + Math.round(h) + ' meter (' + (b * h / 1e6).toFixed(2) + ' km2).';
  if (b > MAX_ZIJDE || h > MAX_ZIJDE) t += ' Te groot: maximaal ' + MAX_ZIJDE + ' x ' + MAX_ZIJDE + ' m.';
  return t;
}
function wisGebied() {
  gebied = null; hoeken = [];
  gebiedInfo.textContent = 'Nog geen gebied gekozen.';
  if (vlak) { map.removeLayer(vlak); vlak = null; }
  planOpslaan();
}
map.on('mousedown', e => {
  const oe = e.originalEvent;
  if (!oe || oe.button !== 0 || !(tekenmodus || oe.shiftKey)) return;
  wisGebied();
  slepen = {start: naarRD(e.latlng), eind: null};
  if (oe.preventDefault) oe.preventDefault();                  // geen tekst selecteren tijdens het slepen
  gebiedInfo.textContent = 'Sleep naar de tegenoverliggende hoek en laat los.';
});
map.on('mousemove', e => {
  if (!slepen) return;
  slepen.eind = naarRD(e.latlng);
  const g = rechthoekRD(slepen.start, slepen.eind);
  toonGebied(g);
  gebiedInfo.textContent = gebiedTekst(g);
});
function eindeSlepen() {
  if (!slepen) return;
  const s = slepen;
  slepen = null;
  zetTekenmodus(false);
  if (!s.eind) { gebiedInfo.textContent = 'Sleep over de kaart om een gebied te tekenen.'; return; }
  const g = rechthoekRD(s.start, s.eind);
  if (g.xmax - g.xmin < 2 || g.ymax - g.ymin < 2) {
    wisGebied();
    gebiedInfo.textContent = 'Dat gebied is te klein; sleep een grotere rechthoek.';
    return;
  }
  gebied = g;
  toonGebied(g);
  gebiedInfo.textContent = gebiedTekst(g);
  planOpslaan();
}
window.addEventListener('mouseup', eindeSlepen);               // ook als je buiten de kaart loslaat
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  if (slepen) { slepen = null; wisGebied(); gebiedInfo.textContent = 'Tekenen geannuleerd.'; }
  zetTekenmodus(false);
});
tekenknop.onclick = () => zetTekenmodus(!tekenmodus);

document.getElementById('heelnl').onclick = () => map.fitBounds(NEDERLAND);
document.getElementById('zoek').onclick = async () => {
  const q = document.getElementById('adres').value;
  try {
    const r = await fetch('https://api.pdok.nl/bzk/locatieserver/search/v3_1/free?rows=1&q=' + encodeURIComponent(q));
    const d = await r.json();
    const m = d.response.docs[0].centroide_ll.match(/POINT\\(([-0-9.]+) ([-0-9.]+)\\)/);
    map.setView([parseFloat(m[2]), parseFloat(m[1])], 18);
  } catch (e) { gebiedInfo.textContent = 'Adres niet gevonden.'; }
};

// Een eigen bevestigingsvenster: confirm() werkt niet altijd in een ingebouwd browservenster (zoals het Archicad-palet).
function bevestig(tekst) {
  return new Promise(klaar => {
    const laag = document.createElement('div');
    laag.style.cssText = 'position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,.4);display:flex;' +
                         'align-items:center;justify-content:center;z-index:9999';
    const doos = document.createElement('div');
    doos.style.cssText = 'background:#fff;padding:16px;max-width:440px;border-radius:6px;font-size:14px;white-space:pre-wrap';
    doos.textContent = tekst;
    const rij = document.createElement('div');
    rij.style.cssText = 'display:flex;gap:8px;margin-top:12px';
    const sluit = antwoord => { document.body.removeChild(laag); klaar(antwoord); };
    const ja = document.createElement('button'); ja.textContent = 'Doorgaan'; ja.onclick = () => sluit(true);
    const nee = document.createElement('button'); nee.textContent = 'Annuleren'; nee.onclick = () => sluit(false);
    rij.appendChild(ja); rij.appendChild(nee); doos.appendChild(rij); laag.appendChild(doos);
    document.body.appendChild(laag);
  });
}

document.getElementById('importeer').onclick = async () => {
  if (!gebied) { status.textContent = 'Kies eerst een gebied op de kaart.'; return; }
  opslaanNu();                                                     // de keuzes van deze import onthouden
  const aangevinkt = vinkjes().filter(v => v.checked);
  const lagen = aangevinkt.map(v => v.value);
  const plan = planToken;
  const gebouwen = document.getElementById('drie_gebouwen').checked;
  const gebouwenmateriaal = true;                                  // dak, muur en grondvlak krijgen altijd hun oppervlak
  const terrein = document.getElementById('drie_terrein').checked;
  const terreinnaad = true;                                        // de naadsluiting staat altijd aan
  const terreinoverslaan = '';
  const terreinskirt = document.getElementById('drie_skirt').value;
  const terreindekken = true;                          // viaducten en bruggen: altijd als dun dek
  const naadmaxCm = parseFloat(String(document.getElementById('drie_naadmax').value).replace(',', '.'));
  const terreinnaadmax = isFinite(naadmaxCm) && naadmaxCm >= 0 ? naadmaxCm / 100 : null;
  const uitschieterCm = parseFloat(String(document.getElementById('drie_uitschieter').value).replace(',', '.'));
  const terreinuitschieter = isFinite(uitschieterCm) && uitschieterCm >= 0 ? uitschieterCm / 100 : null;      // m; leeg of ongeldig: de standaardwaarde
  const hoogtemodus = document.getElementById('hoogte_nul').checked ? 'nul' : 'bron';      // bron: NAP uit de 3D Basisvoorziening; nul: vlak op 0 m
  const terreindiepte = parseFloat(String(document.getElementById('drie_diepte').value).replace(',', '.')) || 1;
  const bomen = document.getElementById('drie_bomen').checked;
  const scheidingen = document.getElementById('drie_scheidingen').checked;
  const lichtmasten = document.getElementById('drie_lichtmasten').checked, lichtobject = document.getElementById('drie_lichtobject').value;
  const bouwdelen = document.getElementById('drie_bouwdelen').checked;
  const straatnamen = document.getElementById('straatnamen').checked;
  const groen = document.getElementById('drie_groen').checked, groenobject = document.getElementById('drie_groenobject').value;
  const groenbos = document.getElementById('drie_groen_bos').checked, groenheesters = document.getElementById('drie_groen_heesters').checked;
  const groenmaten = {};
  ['bos', 'heesters'].forEach(s => { groenmaten[s] = {}; ['afstand', 'kroon', 'hoogte'].forEach(m => { groenmaten[s][m] = document.getElementById('groen_' + s + '_' + m).value; }); });
  const stijl2d = true, stijl3d = true;                // kleuren per soort: altijd aan
  const verfijnd2d = true;                                         // de 2D-vlakken staan altijd op lagen per soort
  const boomobject = document.getElementById('drie_boomobject').value;
  if (!lagen.length && !plan && !gebouwen && !terrein && !bomen && !scheidingen && !lichtmasten && !bouwdelen && !groen && !straatnamen) {
    status.textContent = 'Vink minstens een laag, 3D-onderdeel of bestemmingsplan aan.';
    return;
  }
  const pennen = {};
  aangevinkt.forEach(v => {
    const veld = doos.querySelector('input.pen[data-laag="' + v.value + '"]');
    if (veld && veld.value !== '') pennen[v.value] = parseInt(veld.value, 10);
  });
  const alleniveaus = document.getElementById('alleniveaus').checked;
  const planteksten = document.getElementById('planteksten').checked;
  const pv = document.getElementById('perceelteksten');
  const perceelteksten = pv ? pv.checked : false;
  const breedte = gebied.xmax - gebied.xmin, hoogte = gebied.ymax - gebied.ymin;
  const km2 = breedte * hoogte / 1e6;
  if (km2 > 1) {
    let tekst = 'Dit gebied is ' + Math.round(breedte) + ' x ' + Math.round(hoogte) + ' m (' + km2.toFixed(1) + ' km2).\\n\\n';
    if (terrein) tekst += '- Het terrein levert ruwweg ' + Math.round(km2 * 7000) + ' meshes op (2800 tot 13700 per km2).\\n';
    if (gebouwen) tekst += '- De gebouwen leveren ruwweg ' + Math.round(km2 * 1500) + ' Morphs op (600 tot 3100 per km2).\\n';
    if (bomen) tekst += '- De bomen leveren ruwweg ' + Math.round(km2 * 1000) + ' objecten op (een schatting; dat hangt sterk af van het gebied).\\n';
    tekst += '\\nDat kan lang duren en Archicad traag maken. Doorgaan?';
    if (!(await bevestig(tekst))) { status.textContent = 'Import geannuleerd.'; return; }
  }
  status.textContent = 'Bezig met importeren van ' + lagen.length + ' lagen' +
    (plan ? ', het bestemmingsplan' : '') + (gebouwen ? ', 3D-gebouwen' : '') + (terrein ? ', 3D-terrein' : '') +
    (bomen ? ', bomen' : '') + (lichtmasten ? ', lichtmasten' : '') + (bouwdelen ? ', overige bouwdelen' : '') + (groen ? ', groenvlakken' : '') + (straatnamen ? ', straatnamen' : '') +
    '... (kijk in de terminal voor de details)';
  const knop = document.getElementById('importeer'), balk = document.getElementById('balk');
  const stopknop = document.getElementById('stop');
  knop.disabled = true; balk.style.display = 'block'; balk.value = 0; stopknop.style.display = 'block';
  try {
    const r = await fetch('/import', {method: 'POST',
      body: JSON.stringify({...gebied, lagen, alleniveaus, pennen, plan, planteksten, perceelteksten,
                            gebouwen, gebouwenmateriaal, terrein, terreinnaad, terreinoverslaan, terreinskirt, terreindiepte, terreindekken, terreinnaadmax, terreinuitschieter, hoogtemodus,
                            bomen, boomobject, scheidingen, lichtmasten, lichtobject, bouwdelen, straatnamen, groen, groenobject, groenbos, groenheesters, groenmaten, stijl2d, stijl3d, verfijnd2d})});
    const d = await r.json();
    if (d.fout) { status.textContent = 'Fout: ' + d.fout; return; }
    timerStart();
    while (true) {
      await new Promise(ok => setTimeout(ok, POLL_MS));
      const v = await (await fetch('/voortgang')).json();
      balk.value = Math.round(v.fractie * 100);
      if (v.status === 'bezig') { status.textContent = v.tekst + ' (' + Math.round(v.fractie * 100) + '%)'; continue; }
      status.textContent = v.status === 'fout' ? 'Fout: ' + v.fout
        : (v.status === 'gestopt' ? 'Gestopt: ' : 'Klaar: ') + v.aantal + ' elementen getekend.';
      timerKlaar(v);
      break;
    }
  } catch (e) { status.textContent = 'Er ging iets mis: ' + e; timerStop(); }
  finally { knop.disabled = false; balk.style.display = 'none'; stopknop.style.display = 'none'; }
};
document.getElementById('stop').onclick = async () => {
  status.textContent = 'Stoppen na het huidige blok...';
  try { await fetch('/stop', {method: 'POST', body: '{}'}); } catch (e) {}
};

// ---- Instellingen onthouden (in een bestand naast de motor: ze blijven bestaan na een update van de add-on)
const INSTELLING_IDS = __INSTELLING_IDS__;
let _instellingen = null, opslaanTimer = null, herstellen = false;
function instellingen() { return _instellingen || (_instellingen = fetch('/instellingen').then(r => r.json()).catch(() => ({}))); }
function verzamelInstellingen() {
  const o = {velden: {}, lagen: {}, pennen: {}};
  INSTELLING_IDS.forEach(id => { const e = document.getElementById(id); if (e) o.velden[id] = (e.type === 'checkbox' || e.type === 'radio') ? !!e.checked : e.value; });
  const pt = document.getElementById('perceelteksten'); if (pt) o.velden.perceelteksten = !!pt.checked;
  vinkjes().forEach(v => { o.lagen[v.value] = !!v.checked; });
  [...doos.querySelectorAll('input.pen')].forEach(p => { if (p.value !== '') o.pennen[p.dataset.laag] = p.value; });
  if (gebied) o.gebied = gebied;
  const c = map.getCenter(); o.kaart = {lat: c.lat, lng: c.lng, zoom: map.getZoom()};
  return o;
}
function opslaanNu() {
  if (herstellen) return;
  fetch('/instellingen', {method: 'POST', body: JSON.stringify(verzamelInstellingen())}).catch(() => {});
}
function planOpslaan() { if (herstellen) return; clearTimeout(opslaanTimer); opslaanTimer = setTimeout(opslaanNu, 800); }
function pasVeldenToe(o) {
  const v = (o && o.velden) || {};
  Object.keys(v).forEach(id => {
    if (INSTELLING_IDS.indexOf(id) < 0) return;                    // alleen velden die de pagina kent
    const e = document.getElementById(id);
    if (!e || e.dataset.nietbeschikbaar) return;                 // alleen een onderdeel dat de add-on niet kent, slaan we over
    if (e.type === 'checkbox' || e.type === 'radio') e.checked = !!v[id]; else e.value = v[id];
  });
  if (v.drie_boomobject !== undefined) boomZoek(boomInvoer.value);
  if (v.drie_lichtobject !== undefined) lampZoek(lampInvoer.value);
  if (v.drie_groenobject !== undefined) groenZoek(groenInvoer.value);
  werkSubopties(); zetPlanTeksten();
}
function pasLagenToe(o) {
  if (!o) return;
  vinkjes().forEach(vk => { if (o.lagen && vk.value in o.lagen) vk.checked = !!o.lagen[vk.value]; });
  [...doos.querySelectorAll('input.pen')].forEach(p => { if (o.pennen && p.dataset.laag in o.pennen) p.value = o.pennen[p.dataset.laag]; });
  const pt = document.getElementById('perceelteksten'); if (pt && o.velden && 'perceelteksten' in o.velden) pt.checked = !!o.velden.perceelteksten;
}
function pasGebiedToe(o) {
  if (o && o.gebied && o.gebied.xmin !== undefined) { gebied = o.gebied; toonGebied(gebied); gebiedInfo.textContent = 'Vorig gebied teruggezet. ' + gebiedTekst(gebied); }
  if (o && o.kaart && isFinite(o.kaart.lat) && isFinite(o.kaart.lng)) map.setView([o.kaart.lat, o.kaart.lng], o.kaart.zoom || 12);
}
instellingen().then(o => { pasVeldenToe(o); pasGebiedToe(o); });
const paneelEl = document.getElementById('paneel');
paneelEl.addEventListener('change', planOpslaan);
paneelEl.addEventListener('input', planOpslaan);
map.on('moveend', planOpslaan);
document.getElementById('resetinstellingen').onclick = async ev => {
  if (ev && ev.preventDefault) ev.preventDefault();
  herstellen = true;
  try { await fetch('/instellingen', {method: 'POST', body: JSON.stringify({wis: true})}); } catch (e) {}
  location.reload();
};
// ---- een nieuwe versie?
fetch('/update').then(r => r.json()).then(d => {
  if (!d || !d.nieuwe) return;
  const m = document.getElementById('updatemelding'); m.style.display = 'block'; m.textContent = '';
  m.appendChild(document.createTextNode('Er is een nieuwe versie beschikbaar: ' + d.nieuwe.versie + '. '));
  const a = document.createElement('a'); a.href = '#'; a.textContent = 'Bekijk de nieuwe versie';
  a.onclick = ev => { if (ev && ev.preventDefault) ev.preventDefault(); fetch('/openen?url=' + encodeURIComponent(d.nieuwe.url)); };
  m.appendChild(a);
}).catch(() => {});
</script></body></html>
"""


def start_job(aanvraag):
    """Start de import op de achtergrond, zodat de webpagina de voortgang kan volgen en kan stoppen."""
    with JOB_SLOT:
        if JOB["status"] == "bezig":
            return {"fout": "Er loopt al een import; wacht tot die klaar is of stop hem."}
        JOB.update(id=JOB["id"] + 1, status="bezig", tekst="Starten...", fractie=0.0, aantal=None, fout=None,
                   stop=False, start=time.time(), einde=None, fases=[])
        taak = JOB["id"]

    def werk():
        try:
            aantal = importeer(aanvraag)
            with JOB_SLOT:
                JOB.update(status="gestopt" if JOB["stop"] else "klaar", aantal=aantal, einde=time.time(),
                           fractie=JOB["fractie"] if JOB["stop"] else 1.0, tekst="Klaar")
        except Exception as fout:
            print("FOUT:", fout)
            with JOB_SLOT:
                JOB.update(status="fout", fout=str(fout), einde=time.time())
    threading.Thread(target=werk, daemon=True).start()
    return {"job": taak}


class Handler(BaseHTTPRequestHandler):
    def stuur(self, inhoud, soort):
        self.send_response(200)
        self.send_header("Content-Type", soort)
        self.send_header("Content-Length", str(len(inhoud)))
        self.end_headers()
        self.wfile.write(inhoud)

    def stuur_json(self, data):
        self.stuur(json.dumps(data).encode("utf-8"), "application/json")

    def do_GET(self):
        pad = urlparse(self.path).path
        if pad == "/lagen":
            try:
                lijst = haal_lagenlijst()
            except Exception as fout:
                print("FOUT bij ophalen lagenlijst:", fout)
                lijst = []
            self.stuur_json(lijst)
        elif pad == "/extern":
            webbrowser.open(f"http://localhost:{SERVER['poort']}/")
            self.stuur_json({"geopend": True})
        elif pad == "/voortgang":
            with JOB_SLOT:
                antwoord = dict(JOB)
                if antwoord.get("start"):
                    antwoord["verstreken"] = round((antwoord.get("einde") or time.time()) - antwoord["start"], 1)
                self.stuur_json(antwoord)
        else:
            pagina = (PAGINA.replace("__MAX_PLAN_MB__", str(MAX_PLAN_MB)).replace("__MAX_ZIJDE__", str(MAX_ZIJDE))
                      .replace("__BESCHIKBAAR__", json.dumps(BESCHIKBAAR)).replace("__VERSIE__", VERSIE)
                      .replace("__INSTELLING_IDS__", json.dumps(_instelling_ids(PAGINA))))
            self.stuur(pagina.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self):
        delen = urlparse(self.path)
        lengte = int(self.headers.get("Content-Length", 0))
        if delen.path == "/planupload":
            naam = parse_qs(delen.query).get("naam", ["plan.gml"])[0]
            if lengte > MAX_PLAN_MB * 1024 * 1024:
                self.close_connection = True
                self.stuur_json({"fout": f"Bestand is groter dan {MAX_PLAN_MB} MB."})
                return
            try:
                antwoord = ontvang_plan(self.rfile, lengte, naam)
            except Exception as fout:
                antwoord = {"fout": f"Bestand verwerken mislukt: {fout}"}
            self.stuur_json(antwoord)
            return
        aanvraag = json.loads(self.rfile.read(lengte) or b"{}")
        if delen.path == "/stop":
            JOB["stop"] = True
            self.stuur_json({"gestopt": True})
            return
        self.stuur_json(start_job(aanvraag))


def start_server(voorkeur=SERVER_POORT):
    """Start de server op de eerste vrije poort vanaf `voorkeur`. Geeft (server, poort)."""
    for poort in range(voorkeur, voorkeur + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", poort), Handler)
        except OSError:
            continue
        server.daemon_threads = True
        SERVER["poort"] = poort
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server, poort
    raise RuntimeError(f"Geen vrije poort gevonden vanaf {voorkeur}.")


if __name__ == "__main__":
    print("kaart.py wordt door de motor (engine.py) gebruikt; start de add-on in Archicad.")
