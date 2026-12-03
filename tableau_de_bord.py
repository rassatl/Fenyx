"""
« Mes factures » : la page qui aide à rassembler ses justificatifs d'achat après un sinistre.

- `ecrire_html()` génère « Mes factures.html » à la racine du dossier Factures
  (consultation simple, d'un double-clic).
- `TableauDeBord(...).lancer()` démarre un petit serveur sur cet ordinateur
  (http://127.0.0.1, invisible depuis le réseau) qui permet en plus, depuis la page :
    * de chercher les factures dans les e-mails (Gmail) ;
    * de constituer le dossier pour l'assurance (objets, montants, numéro de sinistre) ;
    * d'en faire un seul PDF (liste + factures) et de l'envoyer par e-mail ;
    * d'ouvrir l'Explorateur sur un document ;
    * sur demande, d'ouvrir l'outil depuis un téléphone connecté au même Wi-Fi (QR code).
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import mimetypes
import os
import re
import secrets
import smtplib
import socket
import socketserver
import ssl
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import webbrowser
from collections import deque
from collections.abc import Callable
from email.message import EmailMessage
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from categories import DOSSIER_AJOUTS, UTILES_ASSURANCE

try:  # aperçus des PDF
    import pypdfium2 as pdfium
    from PIL import Image  # noqa: F401  (nécessaire à pypdfium2 pour produire l'image)
except ImportError:
    pdfium = None
try:  # lecture de l'inventaire des biens et rapprochement avec les factures
    import inventaire as moteur_inventaire
except ImportError:
    moteur_inventaire = None
try:  # texte, montants, fusion des PDF
    from pypdf import PdfReader, PdfWriter
except ImportError:
    PdfReader = PdfWriter = None
try:  # page de garde du dossier
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos
except ImportError:
    FPDF = None
try:  # QR code pour le téléphone
    import segno
except ImportError:
    segno = None

APP_ID = "mes-factures"
NOM_HTML = "Mes factures.html"
FICHIER_CACHE = ".cache_factures.json"       # e-mails déjà traités (fichier caché)
FICHIER_DOSSIER = ".dossier_assurance.json"  # dossier pour l'assurance (fichier caché)
FICHIER_LIEN = ".lien_expert.json"           # dossier de l'expert auquel cet outil est relié (fichier caché)
FICHIER_SUIVI = "fenyx.json"                 # fiche jointe au PDF du dossier, lue par l'espace expert
DOSSIER_INVENTAIRE = "Mon inventaire"        # inventaire des biens rempli par l'assuré (PDF)
MODELE = Path(__file__).with_name("modele_tableau_de_bord.html")
MODELE_CONNEXION = Path(__file__).with_name("modele_connexion.html")
LIMITE_ENVOI = 18 * 1024 * 1024  # Gmail : 25 Mo encodage compris ≈ 18 Mo de fichiers
LIMITE_AJOUT = 25 * 1024 * 1024  # taille maximale d'un document ajouté à la main
TYPES_DOCUMENT = {  # nature d'un justificatif du dossier
    "facture": "Facture", "ticket": "Ticket de caisse", "papier": "Facture papier",
    "photo": "Photo de l'objet", "releve": "Relevé bancaire", "autre": "Autre justificatif",
}
SIGNATURES = {b"%PDF": "pdf", b"\xff\xd8\xff": "jpg", b"\x89PNG\r\n\x1a\n": "png"}
INACTIVITE_MAX = 4 * 3600        # le serveur s'arrête seul après 4 h sans utilisation
COOKIE = "acces_factures"
RE_NOM = re.compile(r"^(\d{4}-\d{2}-\d{2})_([^_]+)_(.+)$")
RE_EMAIL = re.compile(r"^[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+$")
RE_TICKET = re.compile(r"ticket.?(de.?)?caisse", re.IGNORECASE)
IGNORES = {"desktop.ini", "thumbs.db", NOM_HTML.lower()}


try:
    import ia_documents  # brique d'IA : lecture des photos et des PDF scannés (OCR)
    import origine_ia    # marques laissées par une IA générative, pour l'expert
except Exception:  # l'appli fonctionne sans
    ia_documents = origine_ia = None


def lecture_ocr(chemin: Path) -> tuple[str, str | None]:
    """Texte d'une photo ou d'un PDF scanné, et type de pièce reconnu. ("", None) si l'OCR n'est pas installé."""
    if ia_documents is None or not ia_documents.ocr_disponible():
        return "", None
    try:
        texte, source = ia_documents.lire_texte(chemin)
        return texte, ia_documents.classer(texte, source)[0]
    except Exception:
        return "", None


def ecrire_fichier_cache(chemin: Path, texte: str) -> None:
    """Écrit un fichier caché (Windows refuse d'écraser un fichier caché : on retire l'attribut le temps d'écrire)."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetFileAttributesW(str(chemin), 0x80)
        chemin.write_text(texte, encoding="utf-8")
        ctypes.windll.kernel32.SetFileAttributesW(str(chemin), 0x02)
    else:
        chemin.write_text(texte, encoding="utf-8")


def normaliser(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", (texte or "").replace("’", "'"))
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texte.lower()).strip()


# ---------------------------------------------------------------------------
# Montant d'une facture (repéré automatiquement, toujours « à vérifier »)
# ---------------------------------------------------------------------------
_RE_DECIMAL = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ .,]\d{3})+|\d+)[.,](\d{2})(?!\d|[.,]\d)(?!\s?%)")
_RE_ENTIER_EURO = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ .]\d{3})+|\d+) ?(?:€|eur\b|euros?\b)")
_RE_EURO = re.compile(r"€|\beur\b|\beuros?\b")
_LIBELLES = [  # du plus fiable au moins fiable
    re.compile(r"net a payer|total a payer|montant a payer|reste a payer|montant regle|total regle|total paye|"
               r"montant paye"),
    re.compile(r"total ttc|montant ttc|total t\.t\.c|\bttc\b"),
    re.compile(r"montant total|total amount|amount due|amount paid|total paid|grand total|total due|"
               r"total de la facture|total facture|order total|total (de la )?commande"),
    re.compile(r"\btotal\b|\bmontant\b|\bamount\b"),
]


def _montants(segment: str) -> list[float]:
    valeurs = [int(re.sub(r"\D", "", m.group(1)) or 0) + int(m.group(2)) / 100 for m in _RE_DECIMAL.finditer(segment)]
    valeurs += [float(int(re.sub(r"\D", "", m.group(1)) or 0)) for m in _RE_ENTIER_EURO.finditer(segment)]
    return [v for v in valeurs if 0 < v < 100_000]


def detecter_montant(texte_brut: str) -> float | None:
    # certains PDF écrivent deux fois le même montant, collé : « 679,00679,00 »
    lignes = [re.sub(r"(\d+[.,]\d{2})\1", r"\1", normaliser(l)) for l in (texte_brut or "").splitlines()]
    candidats: list[tuple[int, float]] = []
    for i, ligne in enumerate(lignes):
        for prio, libelle in enumerate(_LIBELLES):
            correspondances = list(libelle.finditer(ligne))
            if not correspondances:
                continue
            m = correspondances[-1]  # « Total HT 50,00 Total TTC 60,00 » : le dernier libellé
            valeurs = _montants(ligne[m.end():])
            # montant sur la ligne suivante, seulement si la ligne n'est qu'un libellé (pas un en-tête de tableau)
            if (not valeurs and i + 1 < len(lignes) and not ligne[m.end():].strip(" :.()") and m.start() < 25
                    and not re.search(r"[a-z]{3}", re.sub(r"euros?|eur", "", lignes[i + 1]))):  # que des chiffres, pas un article
                valeurs = _montants(lignes[i + 1])
            if valeurs:
                candidats.append((prio, valeurs[0]))
            break
    if candidats:
        meilleure = min(p for p, _ in candidats)
        return round(max(v for p, v in candidats if p == meilleure), 2)
    en_euros = [v for l in lignes if _RE_EURO.search(l) for v in _montants(l)]
    return round(max(en_euros), 2) if en_euros else None


# ---------------------------------------------------------------------------
# Lecture de l'arborescence
# ---------------------------------------------------------------------------
_cache_infos: dict[tuple, dict] = {}
_verrou_infos = threading.Lock()


def infos_pdf(chemin: Path) -> dict:
    """Miniature, montant et texte (pour la recherche par objet) d'un PDF, mis en cache."""
    st = chemin.stat()
    cle = (str(chemin), st.st_mtime_ns, st.st_size)
    with _verrou_infos:
        if cle in _cache_infos:
            return _cache_infos[cle]
    infos = {"apercu": None, "montant": None, "texte": ""}
    if pdfium is not None:
        try:
            doc = pdfium.PdfDocument(str(chemin))
            try:
                page = doc[0]
                largeur = page.get_size()[0] or 595
                image = page.render(scale=420 / largeur).to_pil().convert("RGB")
                page.close()
                tampon = BytesIO()
                image.save(tampon, "JPEG", quality=72, optimize=True)
                infos["apercu"] = "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()
            finally:
                doc.close()
        except Exception:
            pass
    if PdfReader is not None:
        try:
            lecteur = PdfReader(str(chemin), strict=False)
            if not lecteur.is_encrypted or lecteur.decrypt(""):
                textes = []
                for page in lecteur.pages[:3]:
                    try:
                        textes.append(page.extract_text() or "")
                    except Exception:
                        pass
                brut = "\n".join(textes)
                infos["_texte"] = brut
                infos["montant"] = detecter_montant(brut)
                infos["texte"] = normaliser(brut)[:3000]
                if moteur_inventaire:
                    m = RE_NOM.match(chemin.stem)
                    infos["_produits"] = moteur_inventaire.lignes_produits(brut, m.group(3) if m else chemin.stem)
        except Exception:
            pass
    if len(infos["texte"]) < 40:  # PDF scanné : pas de texte, on le lit comme une image
        brut, genre = lecture_ocr(chemin)
        if brut.strip():
            infos["texte"], infos["ocr"], infos["_texte"] = normaliser(brut)[:3000], True, brut
            if genre in ("justificatifs", "devis", "inconnu"):
                infos["montant"] = detecter_montant(brut)
            if moteur_inventaire:
                m = RE_NOM.match(chemin.stem)
                infos["_produits"] = moteur_inventaire.lignes_produits(brut, m.group(3) if m else chemin.stem)
    with _verrou_infos:
        _cache_infos[cle] = infos
    return infos


def infos_image(chemin: Path) -> dict:
    """Miniature d'une photo (JPEG ou PNG), mise en cache."""
    st = chemin.stat()
    cle = (str(chemin), st.st_mtime_ns, st.st_size)
    with _verrou_infos:
        if cle in _cache_infos:
            return _cache_infos[cle]
    infos = {"apercu": None, "montant": None, "texte": ""}
    try:
        from PIL import Image, ImageOps
        with Image.open(chemin) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((420, 420))
            tampon = BytesIO()
            image.save(tampon, "JPEG", quality=72, optimize=True)
            infos["apercu"] = "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()
    except Exception:
        pass
    # photo d'une facture ou d'un ticket : l'OCR lit le texte et le montant
    brut, genre = lecture_ocr(chemin)
    infos["_texte"] = brut
    if brut.strip() and genre != "photos":
        infos["texte"], infos["ocr"] = normaliser(brut)[:3000], True
        if genre in ("justificatifs", "devis"):
            infos["montant"] = detecter_montant(brut)
    with _verrou_infos:
        _cache_infos[cle] = infos
    return infos


def _noeud_fichier(f: Path, racine: Path) -> dict:
    st = f.stat()
    m = RE_NOM.match(f.stem)
    if m:
        date, expediteur, titre = m.group(1), m.group(2), m.group(3)
    else:
        date, expediteur, titre = dt.date.fromtimestamp(st.st_mtime).isoformat(), "", f.stem
    ext = f.suffix.lower().lstrip(".")
    infos = infos_pdf(f) if ext == "pdf" else infos_image(f)
    relatif = f.relative_to(racine)
    return {
        "ajoute": len(relatif.parts) > 1 and relatif.parts[0] == DOSSIER_AJOUTS,
        "type": "fichier",
        "nom": f.name,
        "chemin": f.relative_to(racine).as_posix(),
        "taille": st.st_size,
        "date": date,
        "expediteur": expediteur.strip(),
        "titre": re.sub(r"[_\s]+", " ", titre).strip(),
        "ext": ext,
        "ticket": bool(RE_TICKET.search(f.name)),
        **{k: v for k, v in infos.items() if not k.startswith("_")},
    }


def _noeud_dossier(d: Path, racine: Path) -> dict:
    enfants = []
    try:
        entrees = sorted(d.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError:
        entrees = []
    for e in entrees:
        if e.name.startswith((".", "~$")) or e.name.lower() in IGNORES or e.is_symlink():
            continue
        if e.is_dir():
            if d != racine or e.name != DOSSIER_INVENTAIRE:  # l'inventaire n'est pas une facture
                enfants.append(_noeud_dossier(e, racine))
        elif e.is_file() and e.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png"):
            enfants.append(_noeud_fichier(e, racine))
    chemin = "" if d == racine else d.relative_to(racine).as_posix()
    return {"type": "dossier", "nom": d.name, "chemin": chemin, "enfants": enfants}


def derniere_synchro(racine: Path) -> dict | None:
    try:
        cache = json.loads((racine / FICHIER_CACHE).read_text(encoding="utf-8"))
        info = dict(cache.get("derniere_synchro") or {})
        info["emails_connus"] = len(cache.get("messages") or {})
        return info if info.get("le") else None
    except (OSError, ValueError, AttributeError):
        return None


def chemin_inventaire(racine: Path, adresse: str) -> Path:
    """Chaque compte (adresse e-mail) a son propre inventaire."""
    return racine / DOSSIER_INVENTAIRE / f"Inventaire ({re.sub(r'[^0-9A-Za-z@._+-]', '_', adresse)}).pdf"


_cache_inventaires: dict[tuple, dict] = {}


def etat_inventaire(racine: Path, adresse: str, arbre: dict) -> dict | None:
    """Biens de l'inventaire relié au compte et factures qui peuvent leur correspondre."""
    chemin = chemin_inventaire(racine, adresse)
    if moteur_inventaire is None or not chemin.is_file():
        return None
    st = chemin.stat()
    cle = (str(chemin), st.st_mtime_ns, st.st_size)
    commun = {"chemin": chemin.relative_to(racine).as_posix(),
              "ajoute_le": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}
    if cle not in _cache_inventaires:
        try:
            _cache_inventaires[cle] = moteur_inventaire.lire_inventaire(chemin)
        except ValueError as e:
            _cache_inventaires[cle] = {"erreur": str(e), "biens": [], "total": 0, "titulaire": "", "lecture_complete": False}
    lu = _cache_inventaires[cle]

    objets_saisis = {el["chemin"]: el["objet"] for el in lire_fichier_dossier(racine)["elements"]}
    documents = []

    def parcourir(noeud: dict, rubrique: str | None) -> None:
        for n in noeud["enfants"]:
            if n["type"] == "dossier":
                parcourir(n, rubrique if rubrique is not None else n["nom"])
                continue
            infos = infos_pdf(racine / n["chemin"]) if n["ext"] == "pdf" else {}
            produits, r = infos.get("_produits", []), rubrique or ""
            calcules = infos.setdefault("_objets", {})
            if r not in calcules:
                calcules[r] = moteur_inventaire.objets_dans_facture(produits, r)
            documents.append({"chemin": n["chemin"], "rubrique": r, "produits": produits, "objets": calcules[r],
                              "objet": objets_saisis.get(n["chemin"], "")})

    parcourir(arbre, None)
    return {**commun, **{k: v for k, v in lu.items() if k != "biens"},
            "biens": [{k: b[k] for k in ("id", "piece", "libelle", "valeur")} for b in lu["biens"]],
            "propositions": moteur_inventaire.proposer(lu, documents)}


def collecter(racine: Path, adresse: str, script: Path) -> dict:
    racine = racine.resolve()
    arbre = _noeud_dossier(racine, racine)
    return {
        "genere_le": dt.datetime.now().isoformat(timespec="seconds"),
        "racine": str(racine),
        "adresse": adresse,
        "utiles": UTILES_ASSURANCE,
        "synchro": derniere_synchro(racine),
        "inventaire": etat_inventaire(racine, adresse, arbre),
        "arbre": arbre,
    }


def construire_html(donnees: dict, jeton: str = "", acces: str = "fichier") -> str:
    modele = MODELE.read_text(encoding="utf-8")
    js = (json.dumps(donnees, ensure_ascii=False)
          .replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
    return (modele.replace('"__JETON__"', json.dumps(jeton)).replace('"__ACCES__"', json.dumps(acces))
            .replace("/*__DONNEES__*/null", js))


def construire_page_connexion(proposition: str, jeton: str) -> str:
    """Écran de connexion : reprend l'icône et les styles de la page principale."""
    tete = MODELE.read_text(encoding="utf-8").partition("</head>")[0]
    styles = "\n".join(re.findall(r'<link rel="icon"[^>]*>|<style>.*?</style>', tete, re.S))
    return (MODELE_CONNEXION.read_text(encoding="utf-8").replace("<!--__STYLES__-->", styles)
            .replace('"__JETON__"', json.dumps(jeton)).replace("__PROPOSITION__", proposition))


def ecrire_html(racine: Path, adresse: str, script: Path) -> Path:
    """Génère la page autonome à la racine du dossier (consultation d'un double-clic)."""
    racine.mkdir(parents=True, exist_ok=True)
    chemin = racine / NOM_HTML
    chemin.write_text(construire_html(collecter(racine, adresse, script)), encoding="utf-8")
    return chemin


# ---------------------------------------------------------------------------
# Dossier pour l'assurance
# ---------------------------------------------------------------------------
def _texte(v, n: int) -> str:
    return str(v or "")[:n]


def nettoyer_dossier(brut) -> dict:
    brut = brut if isinstance(brut, dict) else {}
    elements, vus = [], set()
    for el in (brut.get("elements") or [])[:500]:
        if not isinstance(el, dict) or not isinstance(el.get("chemin"), str) or el["chemin"] in vus:
            continue
        vus.add(el["chemin"])
        montant = el.get("montant")
        date_achat = _texte(el.get("date_achat"), 10)
        elements.append({
            "chemin": el["chemin"][:500],
            "objet": _texte(el.get("objet"), 200),
            "montant": round(float(montant), 2) if isinstance(montant, (int, float)) and 0 <= montant < 10**7 else None,
            "type": el.get("type") if el.get("type") in TYPES_DOCUMENT else "",
            "date_achat": date_achat if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_achat) else "",
            "biens": [_texte(b, 200) for b in (el.get("biens") or [])[:50] if isinstance(b, str)],
            "depuis_inventaire": el.get("depuis_inventaire") is True,
            "ajoute_le": _texte(el.get("ajoute_le"), 40),
            "envoye_le": _texte(el.get("envoye_le"), 40),
        })
    envois = [{"le": _texte(e.get("le"), 40), "a": [_texte(x, 200) for x in (e.get("a") or [])][:20],
               "nb": int(e.get("nb") or 0)} for e in (brut.get("envois") or [])[:200] if isinstance(e, dict)]
    return {"nom": _texte(brut.get("nom"), 120), "numero": _texte(brut.get("numero"), 80),
            "date_sinistre": _texte(brut.get("date_sinistre"), 20),
            "email_assureur": _texte(brut.get("email_assureur"), 300), "elements": elements, "envois": envois,
            "refus": [_texte(r, 800) for r in (brut.get("refus") or [])[:2000] if isinstance(r, str)]}


def lire_fichier_dossier(racine: Path) -> dict:
    try:
        brut = json.loads((racine / FICHIER_DOSSIER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        brut = {}
    return nettoyer_dossier(brut)


def _page_de_garde(dossier: dict, lignes: list[dict]) -> bytes | None:
    if FPDF is None:
        return None
    pdf = FPDF(format="A4")
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    polices = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if (polices / "arial.ttf").exists():
        pdf.add_font("Texte", "", str(polices / "arial.ttf"))
        pdf.add_font("Texte", "B", str(polices / ("arialbd.ttf" if (polices / "arialbd.ttf").exists() else "arial.ttf")))
        police, t = "Texte", (lambda s: s)
    else:
        police = "Helvetica"
        t = lambda s: s.replace("€", "EUR").encode("latin-1", "replace").decode("latin-1")  # noqa: E731
    euros = lambda v: (f"{v:,.2f}".replace(",", " ").replace(".", ",") + " €") if v is not None else "—"  # noqa: E731

    def ajuster(texte: str, largeur: float) -> str:
        texte = t(texte)
        while texte and pdf.get_string_width(texte) > largeur - 2:
            texte = texte[:-2] + "…" if len(texte) > 2 else ""
        return texte

    pdf.set_font(police, "B", 18)
    pdf.cell(0, 10, t("Justificatifs d'achat"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(police, "", 11)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(0, 7, t("Dossier de sinistre — liste des biens et justificatifs joints"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(3)
    date_sinistre = dossier.get("date_sinistre") or ""
    try:
        date_sinistre = dt.date.fromisoformat(date_sinistre).strftime("%d/%m/%Y")
    except ValueError:
        pass
    for libelle, valeur in (("Assuré(e)", dossier.get("nom")), ("Numéro de sinistre", dossier.get("numero")),
                            ("Date du sinistre", date_sinistre),
                            ("Document préparé le", dt.date.today().strftime("%d/%m/%Y"))):
        if valeur:
            pdf.set_font(police, "B", 11)
            pdf.cell(48, 7, t(libelle + " :"))
            pdf.set_font(police, "", 11)
            pdf.cell(0, 7, t(str(valeur)), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(5)
    colonnes = [("N°", 9), ("Objet", 50), ("Justificatif", 33), ("Date d'achat", 24), ("Magasin", 40), ("Montant", 24)]
    pdf.set_font(police, "B", 10)
    pdf.set_fill_color(232, 238, 247)
    for titre, largeur in colonnes:
        pdf.cell(largeur, 8, t(titre), border=1, fill=True, align="R" if titre == "Montant" else "L")
    pdf.ln()
    pdf.set_font(police, "", 10)
    total = 0.0
    for i, l in enumerate(lignes, 1):
        valeurs = [str(i), l["objet"], l["nature"], l["date"], l["magasin"], euros(l["montant"])]
        for (titre, largeur), valeur in zip(colonnes, valeurs):
            pdf.cell(largeur, 8, ajuster(valeur, largeur), border=1, align="R" if titre == "Montant" else "L")
        pdf.ln()
        total += l["montant"] or 0
    pdf.set_font(police, "B", 10)
    pdf.cell(sum(c[1] for c in colonnes[:-1]), 8, t("Total"), border=1, align="R")
    pdf.cell(colonnes[-1][1], 8, t(euros(total)), border=1, align="R")
    pdf.ln(12)
    pdf.set_font(police, "", 9)
    pdf.set_text_color(90, 90, 90)
    pdf.multi_cell(0, 5, t("Les justificatifs suivent, dans l'ordre de ce tableau. Les montants sont ceux indiqués "
                           "par l'assuré(e) d'après les factures et justificatifs."))
    return bytes(pdf.output())


def _page_photo(chemin: Path, legende: str) -> bytes:
    """Une page A4 avec la photo (réduite pour garder un fichier léger) et sa légende."""
    from PIL import Image, ImageOps
    with Image.open(chemin) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1600, 1600))
        jpeg = BytesIO()
        image.save(jpeg, "JPEG", quality=80, optimize=True)
        largeur, hauteur = image.size
    if FPDF is None:
        sortie = BytesIO()
        Image.open(jpeg).save(sortie, "PDF", resolution=150.0)
        return sortie.getvalue()
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(False)
    pdf.add_page()
    polices = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if (polices / "arial.ttf").exists():
        pdf.add_font("Texte", "", str(polices / "arial.ttf"))
        pdf.set_font("Texte", "", 11)
    else:
        pdf.set_font("Helvetica", "", 11)
        legende = legende.encode("latin-1", "replace").decode("latin-1")
    pdf.set_xy(15, 12)
    pdf.cell(180, 8, legende)
    zone_l, zone_h = 180, 255  # mm disponibles sous la légende
    echelle = min(zone_l / largeur, zone_h / hauteur)
    l, h = largeur * echelle, hauteur * echelle
    jpeg.seek(0)
    pdf.image(jpeg, x=15 + (zone_l - l) / 2, y=25, w=l, h=h)
    return bytes(pdf.output())


def _nature(el: dict, chemin: Path, ajoute: bool) -> str:
    if el.get("type") in TYPES_DOCUMENT:
        return TYPES_DOCUMENT[el["type"]]
    if RE_TICKET.search(chemin.name):
        return TYPES_DOCUMENT["ticket"]
    if ajoute:
        return TYPES_DOCUMENT["photo"] if chemin.suffix.lower() != ".pdf" else TYPES_DOCUMENT["autre"]
    return TYPES_DOCUMENT["facture"]


def origine(chemin: Path) -> dict | None:
    """Marques d'IA du fichier d'origine : le PDF du dossier ne garde pas les étiquettes des photos."""
    if origine_ia is None:
        return None
    infos = infos_pdf(chemin) if chemin.suffix.lower() == ".pdf" else infos_image(chemin)
    if "origine" not in infos:
        infos["origine"] = origine_ia.examiner(chemin, infos.get("_texte", ""))
    return infos["origine"]


def fiche_suivi(racine: Path, dossier: dict, lignes: list[dict], adresse: str) -> bytes:
    """Ce que montre déjà la page de garde, sous une forme que l'espace expert sait lire, et l'état de l'inventaire."""
    def iso(date: str) -> str:
        return "-".join(reversed(date.split("/"))) if re.fullmatch(r"\d{2}/\d{2}/\d{4}", date) else ""

    vide = lambda v: "" if v == "—" else v  # noqa: E731
    fiche = {"format": 1, "nom": dossier.get("nom"), "numero": dossier.get("numero"), "date_sinistre": dossier.get("date_sinistre"),
             "inventaire": None, "justificatifs": [
                 {"id": hashlib.sha256(l["chemin"].read_bytes()).hexdigest()[:16], "objet": vide(l["objet"]), "nature": l["nature"],
                  "date": iso(l["date"]), "magasin": vide(l["magasin"]), "montant": l["montant"], "biens": l["biens"],
                  "origine": origine(l["chemin"]), "pages": l["pages"]} for l in lignes]}
    inventaire = chemin_inventaire(racine, adresse)
    if adresse and moteur_inventaire and inventaire.is_file():
        try:
            lu = moteur_inventaire.lire_inventaire(inventaire)
            lies = {b for el in dossier["elements"] if (racine / el["chemin"]).is_file() for b in el.get("biens") or []}
            fiche["inventaire"] = {"nb": len(lu["biens"]), "total": lu["total"], "justifies": len(lies & {b["id"] for b in lu["biens"]})}
        except ValueError:
            pass
    return json.dumps(fiche, ensure_ascii=False).encode("utf-8")


def construire_pdf_dossier(racine: Path, dossier: dict, chemins: list[str] | None = None, adresse: str = "") -> bytes:
    if PdfWriter is None:
        raise RuntimeError("La bibliothèque pypdf est nécessaire.")
    lignes = []
    for el in dossier["elements"]:
        if chemins is not None and el["chemin"] not in chemins:
            continue
        chemin = (racine / el["chemin"]).resolve()
        if racine not in chemin.parents or not chemin.is_file() or chemin.suffix.lower() not in (".pdf", ".jpg", ".jpeg", ".png"):
            continue
        relatif = chemin.relative_to(racine)
        ajoute = relatif.parts[0] == DOSSIER_AJOUTS
        m = RE_NOM.match(chemin.stem)
        if el.get("date_achat"):
            date = dt.date.fromisoformat(el["date_achat"]).strftime("%d/%m/%Y")
        else:  # pour un document ajouté, la date du nom de fichier est celle de l'ajout, pas de l'achat
            date = dt.date.fromisoformat(m.group(1)).strftime("%d/%m/%Y") if m and not ajoute else "—"
        magasin = m.group(2) if m and not ajoute else "—"
        detecte = infos_pdf(chemin)["montant"] if chemin.suffix.lower() == ".pdf" else None
        montant = el["montant"] if el.get("montant") is not None else detecte
        lignes.append({"chemin": chemin, "objet": el.get("objet") or "—", "nature": _nature(el, chemin, ajoute),
                       "date": date, "magasin": magasin, "montant": montant, "biens": el.get("biens") or []})
    if not lignes:
        raise ValueError("Le dossier ne contient aucun document.")
    sortie = PdfWriter()
    garde = _page_de_garde(dossier, lignes)
    if garde:
        sortie.append(PdfReader(BytesIO(garde)))
    for i, l in enumerate(lignes, 1):
        debut = len(sortie.pages)
        l["pages"] = []
        try:
            if l["chemin"].suffix.lower() == ".pdf":
                lecteur = PdfReader(str(l["chemin"]), strict=False)
                if lecteur.is_encrypted:
                    lecteur.decrypt("")
            else:
                legende = f"N° {i} — {l['nature']}" + (f" : {l['objet']}" if l["objet"] != "—" else "")
                lecteur = PdfReader(BytesIO(_page_photo(l["chemin"], legende)))
            sortie.append(lecteur)
        except Exception:
            continue
        l["pages"] = [debut, len(sortie.pages)]  # l'espace expert s'en sert pour séparer les factures et les photos
    sortie.add_attachment(FICHIER_SUIVI, fiche_suivi(racine, dossier, lignes, adresse))
    tampon = BytesIO()
    sortie.write(tampon)
    return tampon.getvalue()


def nom_de_fichier_sur(nom: str) -> str:
    nom = unicodedata.normalize("NFC", nom or "")
    nom = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", Path(nom.replace("\\", "/")).name)
    nom = re.sub(r"\.(pdf|jpe?g|png|heic|webp)$", "", nom, flags=re.IGNORECASE)
    nom = re.sub(r"[\s_]+", " ", nom).strip(" .")
    return nom[:60] or "document"


def vers_corbeille(chemin: Path) -> bool:
    """Envoie un fichier dans la Corbeille de Windows (récupérable)."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    class Operation(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    # FO_DELETE + FOF_ALLOWUNDO (Corbeille) | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    op = Operation(None, 3, str(chemin) + "\0", None, 0x40 | 0x10 | 0x04 | 0x400, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not chemin.exists()


def ip_reseau_local() -> str | None:
    """Adresse de cet ordinateur sur le Wi-Fi / réseau local (aucun paquet n'est envoyé)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 80))
        ip = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    return None if ip.startswith("127.") or ip.startswith("169.254.") else ip


PAGE_LIEN_EXPIRE = """<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Mes factures</title>
<style>body{font:18px/1.5 system-ui,sans-serif;background:#f2f7fd;color:#10264d;margin:0;padding:32px 20px}
main{max-width:460px;margin:10vh auto;background:#fff;border:1px solid #cddded;border-radius:14px;padding:28px}
h1{font-size:24px;margin:0 0 12px}</style></head><body><main><h1>Ce lien n'est plus valable</h1>
<p>Sur l'ordinateur, ouvrez « Mes factures », cliquez sur <b>Voir sur mon téléphone</b>, puis scannez à nouveau
le code avec ce téléphone.</p></main></body></html>"""


# ---------------------------------------------------------------------------
# Mise à jour : un outil resté ouvert en arrière-plan ne doit pas afficher les pages d'une autre version
# ---------------------------------------------------------------------------
PAGE_MISE_A_JOUR = PAGE_LIEN_EXPIRE.partition("<h1>")[0].replace("<title>Mes factures</title>", "<title>Mise à jour de Fényx</title>") + """<h1>Fényx a été mis à jour</h1>
<p>Fermez cette page, puis rouvrez l'outil avec son icône du Bureau. Vos dossiers sont conservés.</p></main></body></html>"""


def version_code() -> str:
    return hashlib.sha256(b"".join(f.read_bytes() for f in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()[:16]


VERSION = version_code()  # celle qui tourne, même si les fichiers changent ensuite


def a_jour() -> bool:
    try:
        return version_code() == VERSION
    except OSError:
        return True


def _ping(port: int) -> dict:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            infos = json.loads(r.read())
        return infos if isinstance(infos, dict) else {}
    except Exception:
        return {}


def deja_ouvert(port: int, app: str) -> bool:
    """Vrai si l'outil est déjà ouvert dans cette version. Une autre version est fermée, pour laisser sa place."""
    infos = _ping(port)
    if infos.get("app") != app:
        return False
    if infos.get("version") == VERSION:
        return True
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{base}/", timeout=30) as r:
            jeton = re.search(r'JETON = "([\w-]+)"', r.read().decode("utf-8"))
        entetes = {"X-Jeton": jeton[1] if jeton else "", "Content-Type": "application/json"}
        if app == APP_ID:
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{base}/api/synchro", headers=entetes), timeout=5) as r:
                    if json.loads(r.read()).get("en_cours"):
                        return True  # une recherche d'e-mails est en cours : ne pas la couper
            except urllib.error.HTTPError:
                pass  # personne n'est connecté
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/quitter", b"{}", entetes), timeout=5).close()
        for _ in range(20):
            if not _ping(port):
                return False
            time.sleep(0.25)
    except Exception:
        pass
    # les anciennes versions ne se ferment pas depuis l'écran de connexion
    try:
        sortie = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        trouve = re.search(rf"^\s*TCP\s+127\.0\.0\.1:{port}\s+0\.0\.0\.0:0\s+\S+\s+(\d+)\s*$", sortie, re.M)
        if trouve and int(trouve[1]) != os.getpid():
            subprocess.run(["taskkill", "/F", "/PID", trouve[1]], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            time.sleep(0.5)
    except OSError:
        pass
    return False


# ---------------------------------------------------------------------------
# Lien avec l'espace expert (expert.py) : le dossier est retrouvé avec l'adresse e-mail connectée
# ---------------------------------------------------------------------------
PORTS_EXPERT = (8785, 8786, 8787)   # espace expert ouvert sur le même ordinateur
PORT_WIFI = 8795                    # espace expert ouvert au Wi-Fi
APPEL_WIFI = b"fenyx-expert"
RE_LIEN = re.compile(r"https?://[A-Za-z0-9.-]+(?::\d{1,5})?/lien/[A-Za-z0-9_-]{32}")


class ErreurExpert(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def code_demande(demande: str) -> str:
    """Code à 4 chiffres affiché sur les deux ordinateurs : l'expert vérifie qu'il accepte le bon."""
    return f"{int(hashlib.sha256(demande.encode()).hexdigest(), 16) % 10000:04}"


def chercher_experts(ip: str, cibles: tuple[str, ...] = (), duree: float = 1.5) -> list[str]:
    """Espaces experts ouverts sur le Wi-Fi (« adresse:port »). Aucune information personnelle n'est envoyée."""
    trouves: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as prise:
        prise.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        prise.bind((ip, 0))
        for cible in cibles or ("255.255.255.255", ip.rpartition(".")[0] + ".255"):
            try:
                prise.sendto(APPEL_WIFI, (cible, PORT_WIFI))
            except OSError:
                continue
        fin = time.monotonic() + duree
        while (reste := fin - time.monotonic()) > 0 and len(trouves) < 5:
            prise.settimeout(reste)
            try:
                reponse, (adresse, _) = prise.recvfrom(64)
            except ConnectionResetError:
                continue
            except OSError:
                break
            m = re.fullmatch(re.escape(APPEL_WIFI) + rb" (\d{2,5})", reponse)
            if m and (hote := f"{adresse}:{int(m[1])}") not in trouves:
                trouves.append(hote)
    return trouves


def demander_cle(hote: str, demande: dict, attente: float = 8) -> str | None:
    """Clé du dossier ouvert avec cette adresse e-mail, ou None tant que l'expert n'a pas accepté (Wi-Fi)."""
    try:
        r = json.loads(_interroger(f"http://{hote}/assure", json.dumps(demande).encode(), "", attente))
        cle = r.get("cle")
        return cle if isinstance(cle, str) and RE_LIEN.fullmatch(f"http://{hote}/lien/{cle}") else None
    except (ValueError, AttributeError):
        raise ErreurExpert(502, "La réponse de l'espace expert n'a pas pu être lue.") from None


def appeler_expert(lien: str, action: str, corps: bytes | None = None, nom: str = "", attente: float = 60) -> bytes:
    if not RE_LIEN.fullmatch(lien):
        raise ErreurExpert(400, "Le dossier de l'expert n'est pas valable.")
    return _interroger(f"{lien}/{action}", corps, nom, attente)


def _interroger(url: str, corps: bytes | None, nom: str, attente: float) -> bytes:
    requete = urllib.request.Request(url, data=corps, headers={
        "X-Nom-Fichier": quote(nom), "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), _SansRedirection).open(requete, timeout=attente) as r:
            return r.read(LIMITE_AJOUT + 1)
    except urllib.error.HTTPError as e:
        try:
            message = _texte(json.loads(e.read(10_000))["erreur"], 300)
        except (ValueError, KeyError, TypeError):
            message = "L'espace expert a refusé la demande."
        raise ErreurExpert(e.code if e.code in (400, 403, 404, 409, 413, 415, 422) else 502, message) from None
    except (OSError, ValueError):
        raise ErreurExpert(503, "L'espace de votre expert n'est pas joignable pour le moment. Rien n'est perdu : réessayez plus tard.") from None


def nettoyer_etat_expert(brut: bytes) -> dict:
    """Ce que renvoie l'espace expert, filtré avant d'être gardé ou affiché."""
    try:
        e = json.loads(brut)
        pieces = [{**{k: _texte(p.get(k), 300) for k in ("code", "nom", "de", "aide", "statut", "motif")},
                   "obligatoire": p.get("obligatoire") is True, "nb": int(p.get("nb") or 0)} for p in e["pieces"][:200]]
        date = _texte(e.get("date_sinistre"), 10)
        return {"nom": _texte(e.get("nom"), 120), "numero": _texte(e.get("numero"), 80), 
                "date_sinistre": date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else "", "clos": e.get("clos") is True,
                "inventaire": _texte(e.get("inventaire"), 16), "pieces": pieces}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ErreurExpert(502, "La réponse de l'espace expert n'a pas pu être lue.") from None


# ---------------------------------------------------------------------------
# Serveur
# ---------------------------------------------------------------------------
class _Serveur(ThreadingHTTPServer):
    allow_reuse_address = False  # sous Windows, True permettrait d'écraser un port déjà pris
    daemon_threads = True

    def server_bind(self):
        # HTTPServer cherche le nom réseau de l'adresse (DNS inverse) : jusqu'à 5 s perdues sous Windows
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


NON_CONNECTE = "Connectez-vous d'abord avec votre adresse e-mail."


class _Gestionnaire(SimpleHTTPRequestHandler):
    tdb: "TableauDeBord"
    distant = False  # True pour le serveur ouvert au téléphone

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(self.tdb.racine), **kwargs)

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    # -- sécurité ---------------------------------------------------------------
    def _origines(self) -> set[str]:
        if self.distant:
            return {self.tdb.hote_telephone or ""}
        return {f"127.0.0.1:{self.tdb.port}", f"localhost:{self.tdb.port}"}

    def _hote_ok(self) -> bool:
        return self.headers.get("Host", "") in self._origines()

    def _jeton_ok(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-Jeton", ""), self.tdb.jeton)

    def _cookie_ok(self) -> bool:
        cle = self.tdb.cle_telephone
        if not cle:
            return False
        for morceau in (self.headers.get("Cookie") or "").split(";"):
            nom, _, valeur = morceau.strip().partition("=")
            if nom == COOKIE and secrets.compare_digest(valeur, cle):
                return True
        return False

    def _autorise(self) -> bool:
        return self._hote_ok() and (not self.distant or self._cookie_ok())

    def _envoyer_octets(self, code: int, corps: bytes, type_contenu: str, entetes: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (entetes or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corps)

    def _json(self, code: int, obj: dict) -> None:
        self._envoyer_octets(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                             "application/json; charset=utf-8")

    def _ignorer_corps(self) -> None:
        """Lit le corps d'une requête refusée : sinon Windows coupe la connexion et la page ne voit pas la réponse."""
        try:
            self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 1_000_000))
        except (ValueError, OSError):
            pass

    def list_directory(self, path):
        self.send_error(404)
        return None

    # -- requêtes ---------------------------------------------------------------
    def do_HEAD(self):
        if not self._autorise() or not self.tdb.adresse:
            return self.send_error(403)
        return super().do_HEAD()

    def do_GET(self):
        self.tdb.activite()
        url = urlparse(self.path)
        route = url.path
        if self.distant and route == "/" and "cle" in parse_qs(url.query):
            cle = parse_qs(url.query)["cle"][0]
            if self._hote_ok() and self.tdb.cle_telephone and secrets.compare_digest(cle, self.tdb.cle_telephone):
                # Page servie directement (pas de redirection) et cookie « Lax » : le lien vient de l'appareil
                # photo, donc d'une autre application ; un cookie « Strict » ne serait pas renvoyé par le
                # navigateur. Les actions restent protégées par le jeton secret envoyé dans chaque requête.
                page = construire_html(self.tdb.donnees(), self.tdb.jeton, "telephone")
                return self._envoyer_octets(200, page.encode("utf-8"), "text/html; charset=utf-8", {
                    "Set-Cookie": f"{COOKIE}={cle}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200"})
            return self._envoyer_octets(403, PAGE_LIEN_EXPIRE.encode(), "text/html; charset=utf-8")
        if not self._autorise():
            if self.distant:
                return self._envoyer_octets(403, PAGE_LIEN_EXPIRE.encode(), "text/html; charset=utf-8")
            return self.send_error(403)
        if route == "/api/ping" and not self.distant:
            return self._json(200, {"app": APP_ID, "version": VERSION})
        if route in ("/", "/index.html") and not self.distant and not a_jour():
            return self._envoyer_octets(200, PAGE_MISE_A_JOUR.encode(), "text/html; charset=utf-8")
        if route == "/api/connexion" and not self.distant:
            return self._json(200, self.tdb.etat_connexion()) if self._jeton_ok() else self._json(403, {"erreur": "Accès refusé."})
        if not self.tdb.adresse:  # personne n'est connecté : rien d'autre que l'écran de connexion
            if route in ("/", "/index.html") and not self.distant:
                page = construire_page_connexion(self.tdb.compte.proposition() if self.tdb.compte else "", self.tdb.jeton)
                return self._envoyer_octets(200, page.encode("utf-8"), "text/html; charset=utf-8")
            return self._json(401, {"erreur": NON_CONNECTE})
        if route in ("/", "/index.html"):
            page = construire_html(self.tdb.donnees(), self.tdb.jeton, "telephone" if self.distant else "local")
            return self._envoyer_octets(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if route.startswith("/api/"):
            if not self._jeton_ok():
                return self._json(403, {"erreur": "Accès refusé."})
            if route == "/api/donnees":
                return self._json(200, self.tdb.donnees())
            if route == "/api/etat":
                etat = {"adresse": self.tdb.adresse, "mot_de_passe_connu": bool(self.tdb.mot_de_passe),
                        "synchro_possible": self.tdb.synchroniser is not None}
                if not self.distant:
                    etat["telephone"] = self.tdb.etat_telephone()
                    etat["changer_compte"] = self.tdb.compte is not None
                return self._json(200, etat)
            if route == "/api/synchro":
                return self._json(200, self.tdb.etat_synchro())
            if route == "/api/dossier":
                return self._json(200, self.tdb.lire_dossier())
            if route == "/api/expert":
                return self._json(200, self.tdb.etat_expert())
            if route == "/api/dossier/pdf":
                try:
                    pdf = construire_pdf_dossier(self.tdb.racine, self.tdb.lire_dossier(), adresse=self.tdb.adresse)
                except (ValueError, RuntimeError) as e:
                    return self._json(400, {"erreur": str(e)})
                nom = "Justificatifs sinistre.pdf"
                return self._envoyer_octets(200, pdf, "application/pdf", {
                    "Content-Disposition": f"attachment; filename=\"Justificatifs-sinistre.pdf\"; "
                                           f"filename*=UTF-8''{quote(nom)}"})
            return self._json(404, {"erreur": "Route inconnue."})
        if any(morceau.startswith(".") for morceau in route.split("/") if morceau):
            return self.send_error(404)  # fichiers cachés (mémoire, dossier) jamais servis
        return super().do_GET()

    def do_POST(self):
        self.tdb.activite()
        origine = self.headers.get("Origin")
        if (not self._autorise() or not self._jeton_ok()
                or (origine and urlparse(origine).netloc not in self._origines())):
            self._ignorer_corps()
            return self._json(403, {"erreur": "Accès refusé."})
        if not self.tdb.adresse and urlparse(self.path).path not in ("/api/connexion", "/api/quitter"):
            self._ignorer_corps()
            return self._json(401, {"erreur": NON_CONNECTE})
        if urlparse(self.path).path in ("/api/ajouter", "/api/inventaire", "/api/expert/piece"):  # le corps est le fichier lui-même, pas du JSON
            try:
                longueur = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                longueur = 0
            if longueur <= 0:
                return self._json(400, {"erreur": "Le fichier est vide."})
            if longueur > LIMITE_AJOUT:
                self.close_connection = True
                return self._json(413, {"erreur": f"Ce fichier est trop lourd (maximum {LIMITE_AJOUT // 1048576} Mo)."})
            donnees = self.rfile.read(longueur)
            if urlparse(self.path).path == "/api/inventaire":
                code, reponse = self.tdb.ajouter_inventaire(donnees)
            elif urlparse(self.path).path == "/api/expert/piece":
                code, reponse = self.tdb.vers_expert("piece", donnees, self.headers.get("X-Nom-Fichier", ""),
                                                     parse_qs(urlparse(self.path).query).get("code", [""])[0])
            else:
                code, reponse = self.tdb.ajouter_document(donnees, self.headers.get("X-Nom-Fichier", ""))
            return self._json(code, reponse)
        try:
            longueur = int(self.headers.get("Content-Length") or 0)
            if longueur > 1_000_000:
                return self._json(413, {"erreur": "Requête trop grosse."})
            corps = json.loads(self.rfile.read(longueur) or b"{}")
            if not isinstance(corps, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"erreur": "Requête invalide."})
        route = urlparse(self.path).path
        locales = {"/api/explorer", "/api/telephone", "/api/quitter", "/api/expert/chercher",
                   "/api/connexion", "/api/deconnexion"}
        if self.distant and route in locales:
            return self._json(403, {"erreur": "Disponible uniquement sur l'ordinateur."})
        if route == "/api/connexion":
            code, reponse = self.tdb.connecter(corps)
        elif route == "/api/deconnexion":
            code, reponse = self.tdb.deconnecter()
        elif route == "/api/explorer":
            code, reponse = self.tdb.ouvrir_explorateur(corps)
        elif route == "/api/envoyer":
            code, reponse = self.tdb.envoyer(corps)
        elif route == "/api/synchro":
            code, reponse = self.tdb.lancer_synchro(corps)
        elif route == "/api/synchro/annuler":
            code, reponse = self.tdb.annuler_synchro()
        elif route == "/api/dossier":
            code, reponse = self.tdb.enregistrer_dossier(corps)
        elif route == "/api/expert/chercher":
            code, reponse = self.tdb.chercher_expert(corps)
        elif route == "/api/expert/inventaire":
            code, reponse = self.tdb.reprendre_inventaire()
        elif route == "/api/expert/dossier":
            code, reponse = self.tdb.vers_expert("dossier")
        elif route == "/api/inventaire/retirer":
            code, reponse = self.tdb.retirer_inventaire()
        elif route == "/api/supprimer":
            code, reponse = self.tdb.supprimer_document(corps)
        elif route == "/api/telephone":
            code, reponse = self.tdb.activer_telephone() if corps.get("activer") else self.tdb.desactiver_telephone()
        elif route == "/api/quitter":
            code, reponse = self.tdb.quitter()
        else:
            code, reponse = 404, {"erreur": "Route inconnue."}
        self._json(code, reponse)


class TableauDeBord:
    ports_expert = PORTS_EXPERT
    cibles_wifi: tuple[str, ...] = ()  # forcées pour les tests ; sinon tout le réseau local

    def __init__(self, racine: Path, adresse: str, script: Path, mot_de_passe: str | None = None,
                 synchroniser: Callable | None = None, ip_telephone: str | None = None, compte=None):
        self.racine = racine.resolve()
        self.adresse = adresse  # vide : personne n'est connecté, la page demande l'adresse
        self.compte = compte    # compte.Compte, ou None si l'adresse est imposée (démonstration, tests)
        self.script = script
        self.jeton = secrets.token_urlsafe(32)
        self.mot_de_passe = (mot_de_passe or os.environ.get("GMAIL_MOT_DE_PASSE_APP", "")).replace(" ", "") or None
        self.port: int | None = None
        self.synchroniser = synchroniser  # fonction de telecharger_factures.py
        self.ip_telephone = ip_telephone  # forcé pour les tests ; sinon détecté
        self.cle_telephone: str | None = None
        self.hote_telephone: str | None = None
        self._serveur: _Serveur | None = None
        self._serveur_telephone: _Serveur | None = None
        self._verrou = threading.Lock()
        self._verrou_dossier = threading.Lock()
        self._verrou_modif = threading.RLock()  # lecture-modification-écriture du dossier
        self._verrou_expert = threading.RLock()  # recherche du dossier de l'expert
        self._demande: dict | None = None        # demande d'accès en attente chez un expert du Wi-Fi
        self._verrou_synchro = threading.Lock()
        self._annuler = threading.Event()
        self._arret = threading.Event()
        self._journal: deque[str] = deque(maxlen=400)
        self._synchro: dict = {"en_cours": False}
        self._derniere_activite = time.monotonic()

    def activite(self) -> None:
        self._derniere_activite = time.monotonic()

    # -- compte -------------------------------------------------------------------
    def connecter(self, corps: dict) -> tuple[int, dict]:
        """N'ouvre l'outil que si l'expert a créé un dossier avec cette adresse (sur cet ordinateur, ou par le Wi-Fi)."""
        from compte import nettoyer_adresse
        if self.compte is None:
            return 409, {"erreur": "Le compte ne peut pas être changé ici."}
        if not self.adresse:
            self._demande, self._demande_erreur = None, ""
            if corps.get("annuler"):
                return 200, self.etat_connexion()
        adresse = nettoyer_adresse(corps.get("adresse"))
        if not adresse:
            return 400, {"erreur": "Cette adresse ne semble pas correcte. Exemple : prenom.nom@gmail.com"}
        if not self.adresse:
            lien = self._lien_expert(self.compte.dossier(adresse), adresse)
            if corps.get("wifi"):
                refus = self._demander_wifi(adresse, lien)
                return refus if refus and refus[0] != 200 else (200, self.etat_connexion())
            if manque := self._dossier_manquant(adresse, lien):
                return 404, {"erreur": "Aucun dossier n'a été trouvé chez votre expert avec cette adresse.", "manque": manque}
        return self._ouvrir_compte(adresse)

    def etat_connexion(self) -> dict:
        with self._verrou_expert:  # demande tout juste acceptée : attend que le dossier soit relié
            return {"connecte": bool(self.adresse), "attente": code_demande(d["demande"]) if (d := self._demande) else "",
                    "erreur": self._demande_erreur}

    def _dossier_manquant(self, adresse: str, lien: dict | None) -> str:
        """Vide si l'expert a un dossier à cette adresse, « absent » s'il n'en a pas, « introuvable » si aucun espace expert ne répond."""
        if lien:
            try:
                appeler_expert(lien["lien"], "etat", attente=5)
                return ""
            except ErreurExpert as e:
                if e.code != 404:
                    return ""  # déjà relié, mais l'expert est éteint : le sinistré garde son accès
        manque = "introuvable"
        for port in self.ports_expert:
            try:
                if demander_cle(f"127.0.0.1:{port}", {"adresse": adresse}, 1.5):
                    return ""
            except ErreurExpert as e:
                if e.code == 404:
                    manque = "absent"
        return manque

    def _ouvrir_compte(self, adresse: str) -> tuple[int, dict]:
        with self._verrou_modif:
            if self.adresse and self.adresse != adresse:
                return 409, {"erreur": "Un autre compte est déjà connecté. Rechargez la page (touche F5)."}
            if not self.adresse:
                try:
                    self.racine = self.compte.connecter(adresse).resolve()
                except OSError as e:
                    return 500, {"erreur": f"Le dossier de ce compte n'a pas pu être préparé ({e})."}
                self.adresse = adresse
        return 200, {"ok": True}

    def deconnecter(self) -> tuple[int, dict]:
        """Oublie l'adresse et le code. Les factures et le dossier restent sur l'ordinateur."""
        if self.compte is None:
            return 409, {"erreur": "Le compte ne peut pas être changé ici."}
        self._demande, self._demande_erreur = None, ""
        with self._verrou_expert, self._verrou_modif:
            with self._verrou_synchro:
                if self._synchro.get("en_cours"):
                    return 409, {"erreur": "Une recherche est en cours. Attendez la fin, ou arrêtez-la, avant de changer de compte."}
                self._synchro = {"en_cours": False}
                self._journal.clear()
            self.compte.oublier()
            self.adresse, self.mot_de_passe = "", None
            self.jeton = secrets.token_urlsafe(32)  # les onglets restés ouverts ne peuvent plus rien modifier
        self.desactiver_telephone()
        return 200, {"ok": True}

    # -- recherche dans Gmail (lancée depuis la page) -----------------------------
    def etat_synchro(self) -> dict:
        with self._verrou_synchro:
            return {**self._synchro, "journal": list(self._journal)[-150:]}

    def lancer_synchro(self, corps: dict) -> tuple[int, dict]:
        if self.synchroniser is None:
            return 501, {"erreur": "Recherche indisponible."}
        try:
            depuis = dt.date.fromisoformat(str(corps.get("depuis")))
            jusqu_au = dt.date.fromisoformat(str(corps["jusqu_au"])) if corps.get("jusqu_au") else None
        except ValueError:
            return 400, {"erreur": "Les dates ne sont pas valides."}
        aujourd_hui = dt.date.today()
        if depuis < dt.date(2004, 1, 1) or depuis > aujourd_hui:
            return 400, {"erreur": "La date de début doit être comprise entre 2004 et aujourd'hui."}
        if jusqu_au and jusqu_au < depuis:
            return 400, {"erreur": "La date de fin est avant la date de début."}
        if jusqu_au and jusqu_au >= aujourd_hui:
            jusqu_au = None
        mot_de_passe = str(corps.get("mot_de_passe") or "").replace(" ", "") or self.mot_de_passe
        if not mot_de_passe:
            return 401, {"erreur": "Le code d'accès Google est nécessaire.", "besoin_mot_de_passe": True}
        with self._verrou_synchro:
            if self._synchro.get("en_cours"):
                return 409, {"erreur": "Une recherche est déjà en cours."}
            self._annuler.clear()
            self._journal.clear()
            self._synchro = {"en_cours": True, "etape": "connexion", "fait": 0, "total": 0, "nouvelles": 0,
                             "ecartes": 0, "doublons": 0, "debut": dt.datetime.now().isoformat(timespec="seconds"),
                             "depuis": depuis.isoformat(), "jusqu_au": jusqu_au.isoformat() if jusqu_au else None}
        options = {"tout": bool(corps.get("tout")), "rescanner": bool(corps.get("rescanner"))}
        threading.Thread(target=self._executer_synchro, args=(depuis, jusqu_au, mot_de_passe, options),
                         daemon=True).start()
        return 202, {"ok": True}

    def annuler_synchro(self) -> tuple[int, dict]:
        self._annuler.set()
        return 200, {"ok": True}

    def _noter(self, ligne: str) -> None:
        print(ligne)
        with self._verrou_synchro:
            self._journal.extend(ligne.splitlines() or [""])

    def _progres(self, infos: dict) -> None:
        self.activite()
        with self._verrou_synchro:
            self._synchro.update(infos)

    def _executer_synchro(self, depuis, jusqu_au, mot_de_passe, options) -> None:
        resultat, erreur, besoin_mdp = None, None, False
        try:
            bilan = self.synchroniser(self.adresse, mot_de_passe, self.racine, depuis, jusqu_au,
                                      journal=self._noter, progres=self._progres, annuler=self._annuler, **options)
            self.mot_de_passe = mot_de_passe
            resultat = {k: getattr(bilan, k) for k in
                        ("trouves", "deja_traites", "a_analyser", "analyses", "nouvelles", "doublons", "ecartes",
                         "annule", "par_categorie")}
        except PermissionError:
            self.mot_de_passe = None
            erreur, besoin_mdp = "Google a refusé ce code d'accès. Vérifiez-le ou créez-en un nouveau.", True
        except Exception as e:
            erreur = f"La recherche n'a pas pu aboutir ({e}). Vérifiez la connexion internet et réessayez."
            self._noter(erreur)
        with self._verrou_synchro:
            self._synchro.update({"en_cours": False, "etape": "termine", "resultat": resultat, "erreur": erreur,
                                  "besoin_mot_de_passe": besoin_mdp,
                                  "fin": dt.datetime.now().isoformat(timespec="seconds")})

    # -- données ---------------------------------------------------------------
    def donnees(self) -> dict:
        with self._verrou:
            d = collecter(self.racine, self.adresse, self.script)
            try:  # garde aussi à jour la version « double-clic »
                (self.racine / NOM_HTML).write_text(construire_html(d), encoding="utf-8")
            except OSError:
                pass
            return d

    def _resoudre(self, relatif) -> Path | None:
        if not isinstance(relatif, str):
            return None
        chemin = (self.racine / relatif).resolve()
        if (chemin == self.racine or self.racine in chemin.parents) and chemin.exists():
            return chemin
        return None

    # -- dossier pour l'assurance -------------------------------------------------
    def lire_dossier(self) -> dict:
        with self._verrou_dossier:
            return lire_fichier_dossier(self.racine)

    def _ecrire_dossier(self, dossier: dict) -> dict:
        dossier = nettoyer_dossier(dossier)
        with self._verrou_dossier:
            ecrire_fichier_cache(self.racine / FICHIER_DOSSIER, json.dumps(dossier, ensure_ascii=False))
        return dossier

    def enregistrer_dossier(self, corps: dict) -> tuple[int, dict]:
        with self._verrou_modif:
            return 200, {"ok": True, "dossier": self._ecrire_dossier(corps.get("dossier") or {})}

    # -- photos et documents ajoutés à la main ------------------------------------
    def ajouter_document(self, donnees: bytes, nom_encode: str) -> tuple[int, dict]:
        """Range un fichier envoyé depuis la page dans « Documents ajoutés » et l'ajoute au dossier."""
        ext = next((e for signature, e in SIGNATURES.items() if donnees.startswith(signature)), None)
        if ext is None:
            return 415, {"erreur": "Ce type de fichier n'est pas accepté : seuls les photos (JPEG, PNG) "
                                   "et les documents PDF peuvent être ajoutés."}
        from urllib.parse import unquote
        base = nom_de_fichier_sur(unquote(nom_encode))
        dossier_ajouts = self.racine / DOSSIER_AJOUTS
        dossier_ajouts.mkdir(exist_ok=True)
        prefixe = "Document" if ext == "pdf" else "Photo"
        chemin = dossier_ajouts / f"{dt.date.today().isoformat()}_{prefixe}_{base}.{ext}"
        n = 2
        while chemin.exists():
            chemin = dossier_ajouts / f"{dt.date.today().isoformat()}_{prefixe}_{base} ({n}).{ext}"
            n += 1
        chemin.write_bytes(donnees)
        relatif = chemin.relative_to(self.racine).as_posix()
        with self._verrou_modif:
            dossier = self.lire_dossier()
            dossier["elements"].append({"chemin": relatif, "objet": "", "montant": None,
                                        "type": "photo" if ext != "pdf" else "", "date_achat": "",
                                        "ajoute_le": dt.datetime.now().isoformat(timespec="seconds"), "envoye_le": ""})
            dossier = self._ecrire_dossier(dossier)
        print(f"  Document ajouté : {relatif}")
        return 200, {"ok": True, "chemin": relatif, "dossier": dossier}

    # -- dossier de l'expert --------------------------------------------------------
    _verrou_lien = threading.Lock()  # une lecture pendant l'écriture ferait croire que le dossier n'est plus relié

    def _lien_expert(self, racine: Path | None = None, adresse: str = "") -> dict | None:
        adresse = adresse or self.adresse
        try:
            with self._verrou_lien:
                l = json.loads(((racine or self.racine) / FICHIER_LIEN).read_text(encoding="utf-8"))
            # avec --dossier, plusieurs comptes partagent ce fichier : le lien d'un autre ne compte pas
            return l if RE_LIEN.fullmatch(l["lien"]) and l.get("adresse", adresse) == adresse else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _reponse_expert(self, l: dict, erreur: str = "") -> dict:
        inv = chemin_inventaire(self.racine, self.adresse)
        sien = hashlib.sha256(inv.read_bytes()).hexdigest()[:16] if inv.is_file() else ""
        return {"relie": True, "etat": l["etat"], "vu_le": l["vu_le"], "erreur": erreur,
                "wifi": not l["lien"].startswith("http://127.0.0.1:"),
                "autre_inventaire": bool(l["etat"].get("inventaire")) and l["etat"]["inventaire"] != sien,
                "attente": code_demande(self._demande["demande"]) if self._demande else ""}

    def _garder_lien(self, lien: str, etat: dict) -> dict:
        l = {"lien": lien, "adresse": self.adresse, "etat": etat, "vu_le": dt.datetime.now().isoformat(timespec="seconds")}
        with self._verrou_lien:
            ecrire_fichier_cache(self.racine / FICHIER_LIEN, json.dumps(l, ensure_ascii=False))
        return self._reponse_expert(l)

    def etat_expert(self) -> dict:
        """Dossier de l'expert. S'il n'y en a pas encore, cherche celui qui est ouvert avec l'adresse connectée."""
        with self._verrou_expert:
            l, reponse = self._lien_expert(), None
            if l:
                try:
                    reponse = self._garder_lien(l["lien"], nettoyer_etat_expert(appeler_expert(l["lien"], "etat", attente=5)))
                except ErreurExpert as e:
                    if e.code == 404:  # dossier supprimé, ou adresse changée par l'expert
                        (self.racine / FICHIER_LIEN).unlink(missing_ok=True)
                    else:
                        reponse = self._reponse_expert(l, str(e))  # dernier état connu
                if reponse and not reponse["etat"]["clos"] and (reponse["wifi"] or not reponse["erreur"]):
                    return reponse
            absent = False  # un espace expert a répondu, mais sans dossier à cette adresse
            for port in self.ports_expert if self.adresse else ():
                hote = f"127.0.0.1:{port}"
                try:
                    cle = demander_cle(hote, {"adresse": self.adresse}, 1.5)
                    lien = f"http://{hote}/lien/{cle}"
                    if cle and not (reponse and l["lien"] == lien):
                        return self._relier(lien)
                except ErreurExpert as e:
                    absent = absent or e.code == 404
            return reponse or {"relie": False, "absent": absent, "attente": code_demande(self._demande["demande"]) if self._demande else "",
                               "erreur": self._demande_erreur}

    _demande_erreur = ""

    def _relier(self, lien: str) -> dict:
        """Garde le dossier trouvé et complète celui du sinistré, sans jamais remplacer ce qu'il a déjà."""
        etat = nettoyer_etat_expert(appeler_expert(lien, "relier", b"", attente=8))
        reponse = self._garder_lien(lien, etat)
        if etat["inventaire"] and not chemin_inventaire(self.racine, self.adresse).exists():
            try:
                self.ajouter_inventaire(appeler_expert(lien, "inventaire"))
            except ErreurExpert:
                pass  # la page propose de le reprendre
            reponse = self._garder_lien(lien, etat)
        with self._verrou_modif:
            dossier = self.lire_dossier()
            for k in ("nom", "numero", "date_sinistre"):
                dossier[k] = dossier[k] or etat[k]
            self._ecrire_dossier(dossier)
        return {**reponse, "nouveau": True}

    def reprendre_inventaire(self) -> tuple[int, dict]:
        l = self._lien_expert()
        if not l:
            return 409, {"erreur": "Aucun dossier d'expert n'est ouvert avec votre adresse."}
        try:
            code, r = self.ajouter_inventaire(appeler_expert(l["lien"], "inventaire"))
        except ErreurExpert as e:
            return e.code, {"erreur": str(e)}
        return (200, self._reponse_expert(l)) if code == 200 else (code, r)

    def chercher_expert(self, corps: dict) -> tuple[int, dict]:
        """L'expert utilise un autre ordinateur du même Wi-Fi : lui demande l'accès, qu'il doit accepter."""
        self._demande, self._demande_erreur = None, ""
        if corps.get("annuler"):
            return 200, self.etat_expert()
        return self._demander_wifi(self.adresse, self._lien_expert()) or (200, self.etat_expert())

    def _demander_wifi(self, adresse: str, l: dict | None) -> tuple[int, dict] | None:
        """None : la demande est partie, l'expert doit l'accepter."""
        ip = self.ip_telephone or ip_reseau_local()
        if not ip:
            return 409, {"erreur": "Cet ordinateur n'est connecté à aucun réseau Wi-Fi."}
        try:
            hotes = chercher_experts(ip, self.cibles_wifi)
        except OSError:
            hotes = []
        if not hotes:
            return 404, {"erreur": "Aucun espace expert n'a été trouvé sur ce Wi-Fi. Vérifiez que votre expert l'a ouvert et qu'il a autorisé les ordinateurs du même Wi-Fi."}
        demande = {"adresse": adresse, "demande": secrets.token_urlsafe(24)}
        if l:  # déjà accepté : l'ordinateur de l'expert a peut-être seulement changé d'adresse
            demande["cle"] = l["lien"].rpartition("/")[2]
        self._demande = demande
        fini = self._suivre_demande(demande, hotes)
        if fini:
            return 200, fini
        threading.Thread(target=self._attendre_accord, args=(demande, hotes), daemon=True).start()
        return None

    def _suivre_demande(self, demande: dict, hotes: list[str]) -> dict | None:
        for hote in list(hotes):
            try:
                cle = demander_cle(hote, demande)
            except ErreurExpert as e:
                if e.code == 403:
                    self._demande_erreur = str(e)
                if e.code in (400, 403, 404):
                    hotes.remove(hote)
                continue
            if cle:
                with self._verrou_expert:
                    if self._demande is not demande:  # annulée, ou compte changé entre-temps
                        return None
                    self._demande, self._demande_erreur = None, ""
                    if not self.adresse:  # demande faite depuis l'écran de connexion
                        code, reponse = self._ouvrir_compte(demande["adresse"])
                        if code != 200:
                            self._demande_erreur = reponse["erreur"]
                            return None
                    try:
                        return self._relier(f"http://{hote}/lien/{cle}")
                    except ErreurExpert as e:
                        self._demande_erreur = str(e)
        return None

    def _attendre_accord(self, demande: dict, hotes: list[str]) -> None:
        fin = time.monotonic() + 15 * 60
        while hotes and time.monotonic() < fin and not self._arret.wait(3) and self._demande is demande:
            if self._suivre_demande(demande, hotes):
                return
        if self._demande is demande:
            self._demande = None
            self._demande_erreur = self._demande_erreur or "Votre expert n'a pas répondu. Relancez la recherche quand il est disponible."

    def vers_expert(self, action: str, donnees: bytes = b"", nom_encode: str = "", piece: str = "") -> tuple[int, dict]:
        """Dépose une pièce demandée, ou tout le dossier des justificatifs, dans l'espace de l'expert."""
        from urllib.parse import unquote
        l = self._lien_expert()
        if not l:
            return 409, {"erreur": "Aucun dossier d'expert n'est ouvert avec votre adresse."}
        racine = self.racine
        try:
            if action == "dossier":
                dossier = self.lire_dossier()
                pdf = construire_pdf_dossier(self.racine, dossier, adresse=self.adresse)
                etat = appeler_expert(l["lien"], "dossier", pdf, "Justificatifs.pdf", 120)
            else:
                if not any(donnees.startswith(s) for s in SIGNATURES):
                    return 415, {"erreur": "Seuls les photos (JPEG, PNG) et les documents PDF peuvent être envoyés."}
                etat = appeler_expert(l["lien"], f"piece?code={quote(piece, safe='')}", donnees, unquote(nom_encode), 120)
            if self.racine != racine:
                return 409, {"erreur": "Le compte a changé pendant l'envoi. Rechargez la page (touche F5)."}
            reponse = self._garder_lien(l["lien"], nettoyer_etat_expert(etat))
        except ErreurExpert as e:
            return e.code, {"erreur": str(e)}
        except (ValueError, RuntimeError) as e:
            return 400, {"erreur": str(e)}
        if action == "dossier":
            maintenant = dt.datetime.now().isoformat(timespec="seconds")
            envoyes = {el["chemin"] for el in dossier["elements"] if (self.racine / el["chemin"]).is_file()}
            with self._verrou_modif:
                dossier = self.lire_dossier()
                for el in dossier["elements"]:
                    if el["chemin"] in envoyes:
                        el["envoye_le"] = maintenant
                dossier["envois"].append({"le": maintenant, "a": ["votre expert"], "nb": len(envoyes)})
                reponse["dossier"] = self._ecrire_dossier(dossier)
        return 200, reponse

    # -- inventaire des biens ------------------------------------------------------
    def ajouter_inventaire(self, donnees: bytes) -> tuple[int, dict]:
        """Vérifie que le PDF est un inventaire lisible, puis le relie au compte (l'ancien part à la Corbeille)."""
        if moteur_inventaire is None:
            return 501, {"erreur": "La lecture des inventaires n'est pas disponible sur cet ordinateur."}
        if not donnees.startswith(b"%PDF"):
            return 415, {"erreur": "Choisissez l'inventaire au format PDF."}
        try:
            lu = moteur_inventaire.lire_inventaire(donnees)
        except ValueError as e:
            return 422, {"erreur": str(e)}
        chemin = chemin_inventaire(self.racine, self.adresse)
        chemin.parent.mkdir(exist_ok=True)
        if chemin.exists() and chemin.read_bytes() != donnees and not vers_corbeille(chemin):
            return 500, {"erreur": "L'ancien inventaire n'a pas pu être remplacé."}
        chemin.write_bytes(donnees)
        return 200, {"ok": True, "nb": len(lu["biens"])}

    def retirer_inventaire(self) -> tuple[int, dict]:
        chemin = chemin_inventaire(self.racine, self.adresse)
        if chemin.exists() and not vers_corbeille(chemin):
            return 500, {"erreur": "L'inventaire n'a pas pu être mis à la Corbeille."}
        return 200, {"ok": True}

    def supprimer_document(self, corps: dict) -> tuple[int, dict]:
        """Met à la Corbeille un document ajouté à la main (jamais une facture venue des e-mails)."""
        chemin = self._resoudre(corps.get("chemin", ""))
        dossier_ajouts = (self.racine / DOSSIER_AJOUTS).resolve()
        if chemin is None or not chemin.is_file() or chemin.parent != dossier_ajouts:
            return 400, {"erreur": "Seuls les documents que vous avez ajoutés peuvent être supprimés."}
        if not vers_corbeille(chemin):
            return 500, {"erreur": "Le document n'a pas pu être mis à la Corbeille."}
        relatif = chemin.relative_to(self.racine).as_posix()
        with self._verrou_modif:
            dossier = self.lire_dossier()
            dossier["elements"] = [e for e in dossier["elements"] if e["chemin"] != relatif]
            dossier = self._ecrire_dossier(dossier)
        return 200, {"ok": True, "dossier": dossier}

    # -- Explorateur -------------------------------------------------------------
    def ouvrir_explorateur(self, corps: dict) -> tuple[int, dict]:
        chemin = self._resoudre(corps.get("chemin", ""))
        if chemin is None:
            return 404, {"erreur": "Ce document est introuvable : il a peut-être été déplacé ou supprimé."}
        if os.name != "nt":
            return 501, {"erreur": "Disponible uniquement sous Windows."}
        if chemin.is_file():
            subprocess.Popen(f'explorer /select,"{chemin}"')
        else:
            subprocess.Popen(f'explorer "{chemin}"')
        return 200, {"ok": True}

    # -- envoi par e-mail --------------------------------------------------------
    def envoyer(self, corps: dict) -> tuple[int, dict]:
        brut = str(corps.get("destinataires") or "")
        destinataires = [d for d in re.split(r"[,;\s]+", brut) if d]
        if not destinataires:
            return 400, {"erreur": "Indiquez l'adresse e-mail de votre assureur."}
        invalides = [d for d in destinataires if not RE_EMAIL.match(d)]
        if invalides:
            return 400, {"erreur": f"Cette adresse e-mail ne semble pas correcte : {', '.join(invalides)}"}
        if len(destinataires) > 20:
            return 400, {"erreur": "20 destinataires maximum."}

        relatifs = [r for r in (corps.get("fichiers") or []) if isinstance(r, str)]
        fichiers = []
        for relatif in relatifs:
            chemin = self._resoudre(relatif)
            if chemin is None or not chemin.is_file():
                return 404, {"erreur": f"Document introuvable : {relatif}"}
            fichiers.append(chemin)
        if not fichiers:
            return 400, {"erreur": "Aucun document à envoyer."}

        pieces: list[tuple[str, bytes, str]] = []
        if corps.get("format") == "pdf_unique":
            try:
                pdf = construire_pdf_dossier(self.racine, self.lire_dossier(), relatifs, self.adresse)
            except (ValueError, RuntimeError) as e:
                return 400, {"erreur": str(e)}
            numero = re.sub(r"[^\w -]+", "", self.lire_dossier().get("numero") or "").strip()
            pieces.append((f"Justificatifs sinistre{' ' + numero if numero else ''}.pdf", pdf, "application/pdf"))
        else:
            for f in fichiers:
                pieces.append((f.name, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream"))
        total = sum(len(p[1]) for p in pieces)
        if total > LIMITE_ENVOI:
            return 413, {"erreur": f"Les pièces jointes sont trop lourdes ({total / 1048576:.1f} Mo) : Gmail accepte "
                                   f"environ 18 Mo par e-mail. Envoyez le dossier en plusieurs fois."}

        mot_de_passe = str(corps.get("mot_de_passe") or "").replace(" ", "") or self.mot_de_passe
        if not mot_de_passe:
            return 401, {"erreur": "Le code d'accès Google est nécessaire.", "besoin_mot_de_passe": True}

        msg = EmailMessage()
        msg["From"] = self.adresse
        msg["To"] = ", ".join(destinataires)
        msg["Subject"] = re.sub(r"[\r\n]+", " ", str(corps.get("objet") or "Justificatifs"))[:250]
        msg.set_content(str(corps.get("message") or "")[:20000] or " ")
        for nom, donnees, type_mime in pieces:
            principal, secondaire = type_mime.split("/", 1)
            msg.add_attachment(donnees, maintype=principal, subtype=secondaire, filename=nom)

        try:
            self.envoyer_smtp(msg, mot_de_passe)
        except smtplib.SMTPAuthenticationError:
            self.mot_de_passe = None
            return 401, {"erreur": "Google a refusé ce code d'accès.", "besoin_mot_de_passe": True}
        except (smtplib.SMTPException, OSError) as e:
            return 502, {"erreur": f"L'envoi n'a pas pu aboutir ({e}). Vérifiez la connexion internet."}
        if self.adresse == msg["From"]:  # le compte a pu changer pendant l'envoi
            self.mot_de_passe = mot_de_passe
        print(f"  Envoyé à {', '.join(destinataires)} : {len(fichiers)} document(s)")

        reponse = {"ok": True, "destinataires": destinataires, "nb": len(fichiers)}
        if corps.get("depuis_dossier"):
            dossier = self.lire_dossier()
            maintenant = dt.datetime.now().isoformat(timespec="seconds")
            for el in dossier["elements"]:
                if el["chemin"] in relatifs:
                    el["envoye_le"] = maintenant
            dossier["envois"].append({"le": maintenant, "a": destinataires, "nb": len(fichiers)})
            reponse["dossier"] = self._ecrire_dossier(dossier)
        return 200, reponse

    def envoyer_smtp(self, msg: EmailMessage, mot_de_passe: str) -> None:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=90) as smtp:
            smtp.login(self.adresse, mot_de_passe)
            smtp.send_message(msg)

    # -- accès depuis un téléphone (même Wi-Fi) ----------------------------------
    def etat_telephone(self) -> dict:
        if not self._serveur_telephone:
            return {"actif": False}
        url = f"http://{self.hote_telephone}/?cle={self.cle_telephone}"
        qr = segno.make(url, error="m").svg_inline(scale=6, border=2, dark="#1d1d1b") if segno else None
        return {"actif": True, "url": url, "qr": qr}

    def activer_telephone(self) -> tuple[int, dict]:
        with self._verrou:
            if not self._serveur_telephone:
                ip = self.ip_telephone or ip_reseau_local()
                if not ip:
                    return 409, {"erreur": "Cet ordinateur n'est connecté à aucun réseau Wi-Fi."}
                gestionnaire = type("GestionnaireTelephone", (_Gestionnaire,), {"tdb": self, "distant": True})
                serveur = None
                for port in (8775, 8776, 8777, 0):
                    try:
                        serveur = _Serveur((ip, port), gestionnaire)
                        break
                    except OSError:
                        continue
                if serveur is None:
                    return 500, {"erreur": "Impossible d'ouvrir l'accès au téléphone."}
                self.cle_telephone = secrets.token_urlsafe(24)
                self.hote_telephone = f"{ip}:{serveur.server_address[1]}"
                self._serveur_telephone = serveur
                threading.Thread(target=serveur.serve_forever, daemon=True).start()
        return 200, self.etat_telephone()

    def desactiver_telephone(self) -> tuple[int, dict]:
        with self._verrou:
            serveur, self._serveur_telephone = self._serveur_telephone, None
            self.cle_telephone = self.hote_telephone = None
        if serveur:
            serveur.shutdown()
            serveur.server_close()
        return 200, {"actif": False}

    # -- arrêt -------------------------------------------------------------------
    def quitter(self) -> tuple[int, dict]:
        if self._serveur:
            threading.Thread(target=self._serveur.shutdown, daemon=True).start()
        return 200, {"ok": True}

    def _surveiller_inactivite(self) -> None:
        while not self._arret.wait(60):
            if (time.monotonic() - self._derniere_activite > INACTIVITE_MAX
                    and not self._synchro.get("en_cours") and self._serveur):
                self._serveur.shutdown()
                return

    # -- lancement ---------------------------------------------------------------
    def demarrer(self) -> _Serveur:
        gestionnaire = type("Gestionnaire", (_Gestionnaire,), {"tdb": self})
        serveur = None
        for port in (8765, 8766, 8767, 8768, 0):
            try:
                serveur = _Serveur(("127.0.0.1", port), gestionnaire)
                break
            except OSError:
                continue
        self.port = serveur.server_address[1]
        self._serveur = serveur
        return serveur

    def lancer(self, ouvrir_navigateur: bool = True) -> None:
        if deja_ouvert(8765, APP_ID):
            print("Mes factures est déjà ouvert : http://127.0.0.1:8765/")
            if ouvrir_navigateur:
                webbrowser.open("http://127.0.0.1:8765/")
            return
        serveur = self.demarrer()  # avant la préparation, qui peut être longue : un second clic retrouve cet outil au lieu d'en ouvrir un autre
        ecoute = threading.Thread(target=serveur.serve_forever, daemon=True)
        ecoute.start()
        url = f"http://127.0.0.1:{self.port}/"
        if self.adresse:
            print("Préparation de « Mes factures » (aperçus des documents)…")
            self.donnees()
        print(f"\nMes factures : {url}")
        print("Laissez cette fenêtre ouverte pendant l'utilisation. Ctrl+C pour arrêter.\n")
        threading.Thread(target=self._surveiller_inactivite, daemon=True).start()
        if ouvrir_navigateur:
            webbrowser.open(url)
        try:
            while ecoute.is_alive():
                ecoute.join(1)
        except KeyboardInterrupt:
            print("\nMes factures est fermé.")
        finally:
            self._arret.set()
            self.desactiver_telephone()
            serveur.server_close()
