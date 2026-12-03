"""
Brique d'IA de Fényx : lire un document déposé et dire de quelle pièce il s'agit.

Pour chaque fichier (PDF ou photo), `analyser()` renvoie :
  - le type de pièce reconnu, parmi les codes de pieces_a_fournir.csv ;
  - un niveau de confiance entre 0 et 1, affiché à l'expert ;
  - le montant et la date lus dans le document, s'il y en a ;
  - la façon dont le texte a été obtenu (texte du PDF ou lecture d'image) ;
  - les marques laissées par une IA générative, s'il y en a (origine_ia.py).

Comment ça marche :
  1. Texte : un PDF qui contient du texte est lu directement. Une photo ou un PDF
     scanné passe par la reconnaissance de caractères (OCR) de Tesseract, en français.
  2. Type de pièce : des indices pondérés (mots et motifs) donnent un score à chaque
     type ; la confiance compare le meilleur score au deuxième.
  3. Option : si la confiance reste basse et qu'une clé GEMINI_API_KEY est définie,
     le texte (numéros masqués) est envoyé à un modèle de langage pour un second avis.
     Sans clé, rien ne sort de l'ordinateur.

Installation sous Windows :
  python -m pip install pytesseract
  puis installer Tesseract (https://github.com/UB-Mannheim/tesseract/wiki)
  en cochant la langue française. Sans Tesseract, seuls les PDF avec texte sont lus.

Essai en ligne de commande :
  python ia_documents.py chemin/vers/document.pdf
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

import origine_ia

# ---------------------------------------------------------------------------
# Bibliothèques facultatives : l'appli continue de tourner sans elles
# ---------------------------------------------------------------------------
try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    Image = ImageOps = None
try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None


def _trouver_tesseract() -> str | None:
    """Chemin de tesseract.exe : variable TESSERACT_CMD, PATH, puis les dossiers d'installation habituels de Windows."""
    if os.environ.get("TESSERACT_CMD") and Path(os.environ["TESSERACT_CMD"]).exists():
        return os.environ["TESSERACT_CMD"]
    trouve = shutil.which("tesseract")
    if trouve:
        return trouve
    if os.name == "nt":
        for base in (os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            chemin = Path(base) / "Tesseract-OCR" / "tesseract.exe"
            if base and chemin.exists():
                return str(chemin)
    return None


if pytesseract is not None and _trouver_tesseract():
    pytesseract.pytesseract.tesseract_cmd = _trouver_tesseract()
try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    PdfReader = None
try:
    import pypdfium2 as pdfium
except ImportError:  # pragma: no cover
    pdfium = None

EXTENSIONS_IMAGE = {".jpg", ".jpeg", ".png"}
TEXTE_MINIMUM = 40          # en dessous, un PDF est considéré comme scanné
SEUIL_CONFIANCE = 0.6       # en dessous, l'expert est invité à vérifier
PAGES_MAX = 3

# ---------------------------------------------------------------------------
# Indices par type de pièce (texte normalisé : minuscules, sans accents)
# Chaque indice : (motif, poids). Un motif est une expression régulière.
# ---------------------------------------------------------------------------
INDICES: dict[str, list[tuple[str, float]]] = {
    "identite": [(r"carte nationale d.?identite", 6), (r"piece d.?identite", 4), (r"titre de sejour", 5), (r"\bidfra", 6), (r"passeport", 4), (r"republique francaise", 1),
                 (r"date de naissance|ne\(e\) le|nee? le", 2), (r"\bnom\b.*\bprenoms?\b|\bprenoms?\b", 1.5),
                 (r"lieu de naissance", 2), (r"\bsexe\b", 1)],
    "rib": [(r"releve d.?identite bancaire", 6), (r"\biban\b", 4), (r"\bbic\b|swift", 3),
            (r"\bfr\d{2}(?: ?\d{4}){2}", 4), (r"code banque|code guichet|cle rib", 3), (r"titulaire du compte", 2),
            (r"domiciliation", 1.5)],
    "justificatifs": [(r"\bfacture\b", 4), (r"ticket de caisse|ticket client", 4), (r"\btotal ttc\b", 2.5),
                      (r"\btva\b", 1.5), (r"\bqte\b|quantite", 1), (r"prix unitaire|p\.u\.", 1.5),
                      (r"commande n|n. de commande|confirmation de commande", 2), (r"merci (pour|de) votre (achat|commande)", 2),
                      (r"(carte|cb) bancaire|paiement", 1)],
    "devis": [(r"\bdevis\b", 6), (r"bon pour accord", 3), (r"validite (de l.?offre|du devis)|valable \d+ jours", 3),
              (r"main d.?oeuvre", 1.5), (r"fourniture et pose", 2)],
    "propriete": [(r"attestation de propriete", 7), (r"office notarial|\bnotaire\b|maitre [a-z]+, notaire", 3),
                  (r"acte (de vente|authentique)", 3), (r"proprietaire(s)? (du bien|de l.?immeuble)", 2),
                  (r"cadastr", 2), (r"service de la publicite fonciere", 2)],
    "pret": [(r"offre de pret|contrat de pret|attestation de pret", 6), (r"mainlevee", 6), (r"capital restant du", 4),
             (r"\btaeg\b|taux annuel effectif", 2), (r"echeance|mensualite", 1.5), (r"emprunteur", 2),
             (r"credit immobilier|pret immobilier", 3)],
    "releves": [(r"releve de compte|releve bancaire|extrait de compte", 6), (r"ancien solde|nouveau solde|solde (crediteur|debiteur)", 4),
                (r"\bdebit\b.*\bcredit\b|\bcredit\b.*\bdebit\b", 2), (r"date operation|date valeur|libelle de l.?operation", 2)],
    "pompiers": [(r"sapeurs?.pompiers", 5), (r"\bsdis\b|service departemental d.?incendie", 5),
                 (r"attestation d.?intervention", 4), (r"intervention (du|le)", 1.5), (r"feu d.?habitation|incendie", 1)],
    "bail": [(r"contrat de location|contrat de bail", 6), (r"\bbail\b", 2), (r"bailleur", 3), (r"locataire", 2.5), (r"loyer mensuel|montant du loyer", 3),
             (r"depot de garantie", 2.5), (r"duree du (contrat|bail)", 2)],
    "etat_des_lieux": [(r"etat des lieux", 7), (r"(d.?)?entree dans les lieux", 2), (r"releve des compteurs", 2),
                       (r"\b(bon|moyen|mauvais) etat\b", 1)],
    "entretien": [(r"ramonage", 6), (r"certificat de ramonage", 3), (r"entretien (annuel )?de (la )?chaudiere", 6),
                  (r"conduit de fumee", 3), (r"attestation d.?entretien", 3)],
    "declaration": [(r"declaration de sinistre", 7), (r"circonstances du sinistre", 3), (r"date du sinistre", 2),
                    (r"numero de (contrat|sinistre)", 1.5)],
    "contrat": [(r"conditions particulieres", 6), (r"contrat (multirisque|d.?assurance)", 3), (r"garanties souscrites", 3),
                (r"franchise", 1.5), (r"cotisation (annuelle|ttc)", 2)],
    "mission": [(r"ordre de mission|lettre de mission", 7), (r"\bmission\b", 1.5), (r"missionn|mandat", 2), (r"evaluer les dommages", 2)],
    "inventaire": [(r"inventaire des (biens|dommages|objets)", 7), (r"biens mobiliers", 3), (r"etat de pertes|liste des biens", 4),
                   (r"valeur (a neuf|d.?achat)", 2), (r"date d.?achat", 1.5)],
}
NOMS = {
    "identite": "Pièce d'identité", "rib": "RIB", "justificatifs": "Facture ou preuve d'achat", "devis": "Devis",
    "propriete": "Attestation de propriété", "pret": "Attestation de prêt ou mainlevée", "releves": "Relevé bancaire",
    "pompiers": "Attestation des pompiers", "bail": "Contrat de location", "etat_des_lieux": "État des lieux",
    "entretien": "Ramonage ou entretien", "declaration": "Déclaration de sinistre", "contrat": "Contrat d'assurance", "mission": "Ordre de mission",
    "inventaire": "Inventaire des biens", "photos": "Photo (peu ou pas de texte)", "inconnu": "Type non reconnu",
}
# Pièces qui peuvent légitimement recevoir un autre type de document
EQUIVALENCES = {"photos_avant": {"photos"}, "relogement": {"justificatifs"}, "justificatifs": {"releves", "photos"}}

MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre"]


def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[ \t]+", " ", t)


def _une_ligne(texte: str) -> str:
    """Texte normalisé sur une seule ligne : un titre coupé en deux (« Inventaire / des biens ») reste reconnu."""
    return re.sub(r"\s+", " ", normaliser(texte))


# ---------------------------------------------------------------------------
# 1. Obtenir le texte
# ---------------------------------------------------------------------------
def ocr_disponible() -> bool:
    if pytesseract is None or Image is None:
        return False
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _preparer(image: "Image.Image") -> "Image.Image":
    image = ImageOps.exif_transpose(image).convert("L")
    if max(image.size) < 1600:  # les petites photos sont mieux lues agrandies
        facteur = 1600 / max(image.size)
        image = image.resize((int(image.width * facteur), int(image.height * facteur)))
    return ImageOps.autocontrast(image)


_LANGUES: str | None = None


def langues() -> str:
    """« fra+eng » si le français est installé, sinon l'anglais seul (moins bon sur les accents)."""
    global _LANGUES
    if _LANGUES is None:
        try:
            dispo = set(pytesseract.get_languages(config=""))
        except Exception:
            dispo = set()
        _LANGUES = "+".join(l for l in ("fra", "eng") if l in dispo) or "eng"
    return _LANGUES


def pdf_scanne_lisible() -> bool:
    return pdfium is not None and ocr_disponible()


def _ocr(image: "Image.Image") -> str:
    image = _preparer(image)
    texte = pytesseract.image_to_string(image, lang=langues(), config="--psm 3")
    if len(texte.strip()) < TEXTE_MINIMUM:  # document peut-être photographié de travers
        for angle in (90, 270):
            essai = pytesseract.image_to_string(image.rotate(angle, expand=True), lang=langues(), config="--psm 3")
            if len(essai.strip()) > len(texte.strip()) * 2:
                texte = essai
    return texte


def lire_texte(chemin: Path) -> tuple[str, str]:
    """Renvoie (texte, source) ; source vaut 'pdf', 'ocr' ou 'aucune'."""
    chemin = Path(chemin)
    ext = chemin.suffix.lower()
    if ext in EXTENSIONS_IMAGE:
        if not ocr_disponible():
            return "", "aucune"
        with Image.open(chemin) as image:
            return _ocr(image), "ocr"
    if ext == ".pdf":
        texte = ""
        if PdfReader is not None:
            try:
                lecteur = PdfReader(str(chemin), strict=False)
                if not lecteur.is_encrypted or lecteur.decrypt(""):
                    texte = "\n".join((p.extract_text() or "") for p in lecteur.pages[:PAGES_MAX])
            except Exception:
                texte = ""
        if len(texte.strip()) >= TEXTE_MINIMUM:
            return texte, "pdf"
        if pdfium is not None and ocr_disponible():
            textes = []
            doc = pdfium.PdfDocument(str(chemin))
            try:
                for i in range(min(len(doc), PAGES_MAX)):
                    page = doc[i]
                    image = page.render(scale=300 / 72).to_pil()
                    page.close()
                    textes.append(_ocr(image))
            finally:
                doc.close()
            return "\n".join(textes), "ocr"
        return texte, "pdf" if texte.strip() else "illisible"
    return "", "aucune"


# ---------------------------------------------------------------------------
# 2. Reconnaître le type de pièce
# ---------------------------------------------------------------------------
def scores(texte: str) -> dict[str, float]:
    t = _une_ligne(texte)
    resultat = {}
    for code, indices in INDICES.items():
        s = 0.0
        for motif, poids in indices:
            if re.search(motif, t):
                s += poids
        resultat[code] = s
    return resultat


def classer(texte: str, source: str = "pdf") -> tuple[str, float, dict[str, float]]:
    s = scores(texte)
    ordre = sorted(s.items(), key=lambda kv: kv[1], reverse=True)
    (meilleur, s1), (_, s2) = ordre[0], ordre[1]
    nb_mots = len(re.findall(r"[a-zA-Z]{3,}", texte or ""))
    if s1 < 3:
        # peu d'indices : une photo sans texte est une photo, sinon on ne sait pas
        # (un PDF qu'on n'a pas pu lire n'est pas une photo : il reste « inconnu »)
        if nb_mots < 15 and source in ("ocr", "aucune"):
            return "photos", 0.7 if nb_mots < 5 else 0.5, s
        return "inconnu", 0.0, s
    # confiance : écart avec le deuxième, et quantité d'indices
    ecart = (s1 - s2) / s1
    force = min(1.0, s1 / 8)
    confiance = round(0.5 * ecart + 0.5 * force, 2)
    return meilleur, confiance, s


# ---------------------------------------------------------------------------
# 3. Montant et date
# ---------------------------------------------------------------------------
def lire_montant(texte: str) -> float | None:
    try:
        from tableau_de_bord import detecter_montant  # même règle que le reste de l'appli
        return detecter_montant(texte)
    except Exception:
        montants = [float(m.replace(" ", "").replace(",", ".")) for m in
                    re.findall(r"(\d[\d ]{0,6}[.,]\d{2})\s*(?:€|eur)", normaliser(texte))]
        return max(montants) if montants else None


RE_DATE_DOC = re.compile(r"(date\s*(du document|d.?emission|de facture)?\s*:?|fait a [^,]{0,40},? le|etabli le|^\s*le)\s*$")


def lire_date(texte: str) -> str | None:
    """Date du document. Priorité à celle annoncée par « Date : », « Fait à …, le », « Établi le » ou « Le … » en début de ligne."""
    t = normaliser(texte)
    candidats = []  # (priorité, position, date)
    for m in re.finditer(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\b", t):
        j, mo, a = int(m.group(1)), int(m.group(2)), int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
        if 1 <= mo <= 12 and 1 <= j <= 31 and 1950 <= a <= 2100:
            candidats.append((m.start(), f"{a:04d}-{mo:02d}-{j:02d}"))
    for m in re.finditer(r"\b(\d{1,2})(?:er)? (" + "|".join(MOIS) + r") (\d{4})\b", t):
        candidats.append((m.start(), f"{int(m.group(3)):04d}-{MOIS.index(m.group(2)) + 1:02d}-{int(m.group(1)):02d}"))
    if not candidats:
        return None
    # le texte qui précède la date sur sa ligne dit si c'est la date du document
    annonces = [(pos, d) for pos, d in candidats if RE_DATE_DOC.search(t[t.rfind("\n", 0, pos) + 1:pos])]
    return min(annonces or candidats)[1]


# ---------------------------------------------------------------------------
# 4. Option : second avis d'un modèle de langage (Gemini), seulement avec une clé
# ---------------------------------------------------------------------------
def masquer(texte: str) -> str:
    """Retire ce qui identifie la personne avant tout envoi : longs numéros, e-mails, téléphones."""
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[e-mail]", texte)
    t = re.sub(r"\b(?:\+33|0)[1-9](?:[ .-]?\d{2}){4}\b", "[téléphone]", t)
    t = re.sub(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}\b", "[IBAN]", t)
    return re.sub(r"\d{6,}", "[numéro]", t)


ERREUR_IA = ""  # dernière erreur d'appel, pour l'évaluation
MODELE_GEMINI = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")


def appeler_gemini(consigne: str, texte: str, cle: str, schema: dict | None = None, delai: int = 30) -> dict:
    """Envoie un texte déjà masqué à Gemini et renvoie sa réponse JSON. Lève l'erreur d'origine en cas d'échec."""
    reglages = {"temperature": 0, "responseMimeType": "application/json", **({"responseSchema": schema} if schema else {})}
    corps = json.dumps({"systemInstruction": {"parts": [{"text": consigne}]},
                        "contents": [{"role": "user", "parts": [{"text": texte}]}],
                        "generationConfig": reglages}).encode()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODELE_GEMINI}:generateContent"
    requete = urllib.request.Request(url, data=corps, method="POST",
                                     headers={"x-goog-api-key": cle, "Content-Type": "application/json"})
    for essai in range(3):  # le service répond parfois 503 (surcharge) ou 429 (trop de requêtes)
        try:
            with urllib.request.urlopen(requete, timeout=delai) as r:
                reponse = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or essai == 2:
                raise
            time.sleep(5 * (essai + 1))
    return json.loads(reponse["candidates"][0]["content"]["parts"][0]["text"])


def avis_gemini(texte: str) -> tuple[str, float] | None:
    """Second avis de Gemini (Google). Le texte est masqué avant l'envoi. Renvoie (type, confiance) ou None."""
    global ERREUR_IA
    cle = os.environ.get("GEMINI_API_KEY")
    if not cle or not texte.strip():
        return None
    types = "; ".join(f"{c} ({NOMS[c]})" for c in list(INDICES) + ["photos", "inconnu"])
    consigne = ("Tu aides un expert en assurance à trier les pièces d'un dossier après un incendie. "
                f"Classe le document dans un seul de ces types, en donnant le code : {types}. "
                'Réponds uniquement en JSON : {"type": "code", "confiance": nombre entre 0 et 1}. '
                "Le texte vient d'une reconnaissance de caractères et peut contenir des fautes. "
                "Certains numéros sont remplacés par [IBAN], [numéro], [e-mail] ou [téléphone]. "
                'Si le texte ne permet pas de décider, réponds "inconnu".')
    try:
        rep = appeler_gemini(consigne, masquer(texte)[:4000], cle)
        code = rep.get("type")
        if code in NOMS:
            return code, float(rep.get("confiance", 0.5))
        ERREUR_IA = f"type inconnu dans la réponse : {code}"
    except urllib.error.HTTPError as e:
        ERREUR_IA = f"HTTP {e.code} : {e.read()[:300].decode(errors='replace')}"
    except Exception as e:
        ERREUR_IA = f"{type(e).__name__} : {e}"
    return None


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------
def analyser(chemin, attendu: str | None = None, second_avis: bool = True) -> dict:
    """Analyse un document. `attendu` = code de la pièce demandée, pour vérifier la correspondance."""
    texte, source = lire_texte(Path(chemin))
    code, confiance, _ = classer(texte, source)
    par = "regles"
    if second_avis and confiance < SEUIL_CONFIANCE:
        avis = avis_gemini(texte)
        if avis and avis[1] > confiance:
            code, confiance, par = avis[0], round(avis[1], 2), "gemini"
    resultat = {
        "type": code, "type_nom": NOMS.get(code, code), "confiance": confiance, "par": par, "source": source,
        "montant": lire_montant(texte) if code in ("justificatifs", "devis") else None,
        "date": lire_date(texte), "a_verifier": confiance < SEUIL_CONFIANCE,
        "origine": origine_ia.examiner(chemin, texte),
    }
    if attendu:
        ok = code == attendu or code in EQUIVALENCES.get(attendu, set())
        resultat["correspond"] = ok if code != "inconnu" else None
    return resultat


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage : python ia_documents.py document.pdf [code_attendu]")
    if not ocr_disponible():
        print("Attention : Tesseract n'est pas installé, les photos et PDF scannés ne seront pas lus.")
    elif pdfium is None:
        print("Attention : pypdfium2 manque (python -m pip install pypdfium2), les PDF scannés ne seront pas lus.")
    print(json.dumps(analyser(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None), ensure_ascii=False, indent=2))
