"""
Origine d'une pièce : le fichier porte-t-il une marque laissée par une IA générative ?

C'est une information pour l'expert, jamais une décision. Tout se passe sur l'ordinateur, sans clé ni Internet.

Ce qui est cherché, du plus sûr au moins sûr :
  1. l'étiquette d'origine écrite par l'outil (normes C2PA et IPTC : ChatGPT, Gemini, Firefly, téléphones…) ;
  2. les traces propres à certains outils (réglages de Stable Diffusion ou ComfyUI, nom du logiciel, étiquette chinoise AIGC) ;
  3. ce qui se voit : l'étoile de Gemini en bas à droite, ou une mention « généré par IA » dans le texte.

`examiner()` renvoie {"niveau", "confiance", "outil", "indices"} ; niveau vaut :
  « genere »  le fichier dit avoir été créé par une IA ;
  « modifie » le fichier dit qu'une IA a retouché une photo ;
  « possible » un indice visible, à vérifier à l'œil ;
  « aucune »  aucune marque trouvée. Cela NE PROUVE PAS que la pièce est authentique : une capture d'écran efface l'étiquette.

Le filigrane invisible SynthID (Google, OpenAI) ne peut pas être lu ici : Google n'ouvre pas son détecteur aux programmes.
La signature de l'étiquette C2PA n'est pas contrôlée : on lit ce que le fichier déclare.

Essai : python origine_ia.py chemin/vers/document
"""
from __future__ import annotations

import html
import io
import json
import re
import sys
import unicodedata
import zlib
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    Image = ImageOps = None
try:
    import numpy as np
except ImportError:  # l'étoile de Gemini n'est alors pas cherchée
    np = None
try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    PdfReader = None

NIVEAUX = {"genere": 3, "modifie": 2, "possible": 1, "aucune": 0}
TEXTE_MAX = 4 * 1024 * 1024  # taille maximale d'un bloc décompressé
PAGES_MAX, IMAGES_MAX = 40, 40

# Codes de l'IPTC. Dans une étiquette C2PA, la lettre qui suit le code peut appartenir au champ suivant : pas de \b à la fin.
RE_GENERE = re.compile(rb"(?<![A-Za-z])trainedAlgorithmicMedia")
RE_MODIFIE = re.compile(rb"compositeWithTrainedAlgorithmicMedia|digitalsourcetype/compositeSynthetic")
RE_PHOTO = re.compile(rb"digitalsourcetype/(?:digitalCapture|computationalCapture)")
OUTILS_C2PA = [(rb"openai|chatgpt|gpt-4o|gpt-image|dall.{1,3}e\b", "ChatGPT (OpenAI)"), (rb"firefly", "Adobe Firefly"), (rb"midjourney", "Midjourney"),
               (rb"samsung", "Samsung"), (rb"microsoft|bing image", "Microsoft"), (rb"canva", "Canva"), (rb"google", "Google (Gemini)"), (rb"adobe", "Adobe")]
# Nom du logiciel, dans les champs prévus pour cela (jamais dans tout le document : on peut acheter un abonnement ChatGPT)
RE_OUTIL = re.compile(r"chatgpt|openai|dall[·\-• ]?e\b|gpt-image|midjourney|stable ?diffusion|sdxl|comfyui|invokeai|novelai|adobe firefly|leonardo\.ai|ideogram"
                      r"|nano ?banana|bing image creator|black forest labs|made with google ai|imagined with ai|made with ai|ai[- ]generated", re.I)
RE_RETOUCHE = re.compile(r"edited with google ai|galaxy ai|edited with ai", re.I)
RE_CHAMP_XMP = re.compile(r"(?:CreatorTool|Credit|softwareAgent|Producer|Software)\b(?:=[\"']|[^>]*>(?:\s*<[^>]+>)*)([^<\"']{2,150})")
RE_REGLAGES = re.compile(r"Steps: \d+, Sampler:|\"class_type\"\s*:\s*\"[A-Za-z]*(?:Sampler|CheckpointLoader|CLIPText)")
RE_AIGC = re.compile(r"AIGC\W.{0,60}?Label\W{1,12}([123])", re.S)
# Mentions lisibles dans le document (texte sans accents, en minuscules)
RE_MENTION = re.compile(r"\b(?:genere|cree|produit|redige|realise)e?s? (?:par|avec|a l.aide d.?|grace a) ?(?:une? |l.)?(?:ia\b|intelligence artificielle|chatgpt|gemini|dall.e|midjourney|copilot)"
                        r"|\b(?:ai|chatgpt|gemini|midjourney)[- ]generated|\b(?:generated|created|made) (?:by|with) (?:an? )?(?:ai\b|artificial intelligence|chatgpt|google ai|gemini|dall.e|midjourney)"
                        r"|image generee par ordinateur \(ia\)")
RE_RESTE = re.compile(r"en tant que modele de langage|as an ai language model|oaicite|contentreference\[|utm_source=chatgpt")


# ---------------------------------------------------------------------------
# 1. Sortir du fichier ce qui décrit son origine
# ---------------------------------------------------------------------------
class _Trouvailles:
    """Blocs lus dans le fichier : étiquettes C2PA, XMP, et champs « logiciel » ou « réglages »."""

    def __init__(self):
        self.c2pa: list[bytes] = []
        self.xmp: list[bytes] = []
        self.champs: list[str] = []
        self.reglages: list[str] = []


def _decompresser(brut: bytes) -> bytes:
    try:
        return zlib.decompressobj().decompress(brut, TEXTE_MAX)
    except zlib.error:
        return b""


def _lire_jpeg(b: bytes, t: _Trouvailles) -> None:
    i, morceaux = 2, {}
    while i + 4 <= len(b) and b[i] == 0xFF:
        marque = b[i + 1]
        if marque == 0xFF:  # octet de remplissage
            i += 1
            continue
        if marque == 0xDA:  # début de l'image
            break
        n = int.from_bytes(b[i + 2:i + 4], "big")
        bloc = b[i + 4:i + 2 + n]
        if marque == 0xEB and bloc[:2] == b"JP":
            # une étiquette longue est coupée en plusieurs blocs ; l'en-tête de 8 octets est répété dans chacun
            boite, numero = bloc[2:4], int.from_bytes(bloc[4:8], "big")
            morceaux.setdefault(boite, []).append((numero, bloc[8:]))
        elif marque == 0xE1 and bloc.startswith(b"http://ns.adobe.com/x"):
            t.xmp.append(bloc)
        elif marque == 0xED:
            t.champs += [m.decode("latin-1") for m in re.findall(rb"(?:Made|Edited|Imagined) with [A-Za-z ]{2,20}", bloc)]
        i += 2 + n
    for liste in morceaux.values():
        liste.sort(key=lambda m: m[0])
        t.c2pa.append(liste[0][1] + b"".join(m[8:] for _, m in liste[1:]))


def _lire_png(b: bytes, t: _Trouvailles) -> None:
    i = 8
    while i + 12 <= len(b):
        n, genre = int.from_bytes(b[i:i + 4], "big"), b[i + 4:i + 8]
        bloc = b[i + 8:i + 8 + n]
        i += 12 + n
        if genre == b"caBX":
            t.c2pa.append(bloc)
        elif genre in (b"tEXt", b"zTXt", b"iTXt"):
            cle, _, reste = bloc.partition(b"\0")
            if genre == b"zTXt":
                reste = _decompresser(reste[1:])
            elif genre == b"iTXt":
                compresse, suite = reste[:1] == b"\x01", reste[2:].split(b"\0", 2)
                reste = suite[2] if len(suite) == 3 else b""
                reste = _decompresser(reste) if compresse else reste
            cle, texte = cle.decode("latin-1"), reste[:TEXTE_MAX].decode("utf-8", "replace")
            if cle == "XML:com.adobe.xmp":
                t.xmp.append(reste[:TEXTE_MAX])
            elif cle.lower() in ("software", "source", "credit"):
                t.champs.append(texte[:300])
            else:
                t.reglages.append(f"{cle} {texte[:20000]}")
        elif genre == b"IEND":
            break


def _lire_exif(image: "Image.Image", t: _Trouvailles) -> None:
    exif = image.getexif()
    t.champs += [str(exif[k])[:300] for k in (0x0131, 0x010F) if exif.get(k)]  # logiciel, marque
    commentaire = exif.get_ifd(0x8769).get(0x9286)
    if isinstance(commentaire, bytes):
        corps = commentaire[8:20008]
        t.reglages += [corps.decode(c, "ignore") for c in (("utf-16-be", "utf-16-le") if commentaire.startswith(b"UNICODE") else ("utf-8",))]


def _lire_image(b: bytes, t: _Trouvailles) -> bool:
    """Étiquettes d'une image ; renvoie vrai si l'étoile de Gemini est visible."""
    if b.startswith(b"\xff\xd8"):
        _lire_jpeg(b, t)
    elif b.startswith(b"\x89PNG"):
        _lire_png(b, t)
    if Image is None:
        return False
    try:
        with Image.open(io.BytesIO(b)) as image:
            _lire_exif(image, t)
            return etoile_gemini(image)
    except Exception:  # image abîmée ou trop grande : les étiquettes déjà lues restent utiles
        return False


def _lire_pdf(chemin: Path, t: _Trouvailles, images: _Trouvailles) -> bool:
    """`t` reçoit ce qui décrit le document, `images` ce qui décrit les images qu'il contient."""
    if PdfReader is None:
        return False
    lecteur = PdfReader(str(chemin), strict=False)
    if lecteur.is_encrypted and not lecteur.decrypt(""):
        return False
    infos = lecteur.metadata or {}
    t.champs += [str(infos[k])[:300] for k in ("/Producer", "/Creator") if infos.get(k)]
    racine = lecteur.trailer["/Root"]
    if "/Metadata" in racine:
        t.xmp.append(racine["/Metadata"].get_object().get_data()[:TEXTE_MAX])
    try:
        for nom, contenus in lecteur.attachments.items():
            t.c2pa += [c for c in contenus if nom.lower().endswith(".c2pa") or b"c2pa" in c[:200]]
    except Exception:
        pass
    etoile, vues = False, set()
    for page in lecteur.pages[:PAGES_MAX]:
        try:
            objets = page["/Resources"]["/XObject"].get_object()
        except (KeyError, TypeError, AttributeError):
            continue
        for nom in objets:
            ref = objets.raw_get(nom)
            cle = getattr(ref, "idnum", id(ref))
            objet = ref.get_object()
            if cle in vues or len(vues) >= IMAGES_MAX or objet.get("/Subtype") != "/Image":
                continue
            vues.add(cle)
            try:
                if "/Metadata" in objet:
                    images.xmp.append(objet["/Metadata"].get_object().get_data()[:TEXTE_MAX])
                brut = getattr(objet, "_data", b"")
                if brut.startswith(b"\xff\xd8"):  # photo rangée telle quelle dans le PDF, avec ses étiquettes
                    etoile |= _lire_image(brut, images)
                elif min(objet.get("/Width", 0), objet.get("/Height", 0)) >= 400:
                    etoile |= etoile_gemini(page.images[nom].image)
            except Exception:
                continue
    return etoile


# ---------------------------------------------------------------------------
# 2. L'étoile visible de Gemini
# ---------------------------------------------------------------------------
COTE = 24            # l'étoile est ramenée à 24 pixels avant la comparaison
SEUIL_ETOILE = 0.80  # ressemblance minimale, entre 0 et 1


def _modele_etoile() -> "np.ndarray":
    """Étoile à quatre branches : |x|^0,6 + |y|^0,6 < 1, dessinée en plus grand puis réduite."""
    g = np.abs((np.arange(COTE * 8) + 0.5) / (COTE * 4) - 1)
    forme = (g[None, :] ** 0.6 + g[:, None] ** 0.6 < 1).astype(float)
    m = forme.reshape(COTE, 8, COTE, 8).mean(axis=(1, 3))
    m -= m.mean()
    return m / np.sqrt((m ** 2).sum())


def ressemblance_etoile(image: "Image.Image") -> float:
    """Meilleure ressemblance avec l'étoile claire que Gemini pose en bas à droite, quelle que soit la taille de l'image."""
    if np is None or Image is None or min(image.size) < 300:
        return 0.0
    l, h = image.size
    modele, mieux = _modele_etoile(), 0.0
    for part in (0.024, 0.029, 0.034, 0.04, 0.047, 0.056, 0.066):  # taille de l'étoile par rapport au grand côté
        etoile = part * max(l, h)
        if etoile < 14:
            continue
        cote = int(min(3.2 * etoile, l, h))  # l'étoile tient dans ce carré
        n = round(cote * COTE / etoile)
        coin = image.crop((l - cote, h - cote, l, h)).convert("RGB").convert("L").resize((n, n), Image.Resampling.BOX if etoile >= COTE else Image.Resampling.BICUBIC)
        vues = np.lib.stride_tricks.sliding_window_view(np.asarray(coin, dtype=float), (COTE, COTE))
        centrees = vues - vues.mean(axis=(2, 3), keepdims=True)
        norme = np.sqrt((centrees ** 2).sum(axis=(2, 3)))
        score = np.where(norme > 4 * COTE, (centrees * modele).sum(axis=(2, 3)) / np.maximum(norme, 1), 0)  # une zone unie ne compte pas
        mieux = max(mieux, float(score.max()))
    return mieux


def etoile_gemini(image: "Image.Image") -> bool:
    return ressemblance_etoile(image) >= SEUIL_ETOILE


# ---------------------------------------------------------------------------
# 3. Conclure
# ---------------------------------------------------------------------------
def _outil_c2pa(bloc: bytes) -> str:
    return next((nom for motif, nom in OUTILS_C2PA if re.search(motif, bloc, re.I)), "")


def _marques(t: _Trouvailles) -> list[tuple[str, str, str]]:
    """Ce que disent les étiquettes : (niveau, outil, indice)."""
    trouves = []
    for bloc in t.c2pa:
        outil = _outil_c2pa(bloc)
        if RE_MODIFIE.search(bloc) or (RE_GENERE.search(bloc) and RE_PHOTO.search(bloc)):
            trouves.append(("modifie", outil, "Étiquette d'origine C2PA : une photo a été retouchée avec une IA"))
        elif RE_GENERE.search(bloc):
            trouves.append(("genere", outil, "Étiquette d'origine C2PA : image créée par une IA"))
    for bloc in t.xmp:
        xmp = html.unescape(bloc.decode("utf-8", "replace"))
        t.champs += RE_CHAMP_XMP.findall(xmp)
        t.reglages.append(xmp)
        if RE_MODIFIE.search(bloc):
            trouves.append(("modifie", "", "Étiquette IPTC : une photo a été retouchée avec une IA"))
        elif RE_GENERE.search(bloc):
            trouves.append(("genere", "", "Étiquette IPTC : image créée par une IA"))
    for champ in t.champs:
        if m := RE_RETOUCHE.search(champ):
            trouves.append(("modifie", "", f"Écrit dans le fichier : « {m.group()} »"))
        elif m := RE_OUTIL.search(champ):
            trouves.append(("genere", "", f"Écrit dans le fichier : « {champ.strip()[:80]} »"))
    for r in t.reglages:
        if RE_REGLAGES.search(r):
            trouves.append(("genere", "Stable Diffusion ou ComfyUI", "Le fichier contient les réglages d'un générateur d'images"))
        if m := RE_AIGC.search(r):
            trouves.append(("genere" if m.group(1) == "1" else "possible", "", "Étiquette AIGC, utilisée par les outils d'IA chinois"))
    return trouves


def examiner(chemin, texte: str = "") -> dict:
    """Marques d'IA dans un PDF, un JPEG ou un PNG. `texte` : texte déjà lu dans le document, s'il y en a."""
    t, images, etoile = _Trouvailles(), _Trouvailles(), False
    try:
        chemin = Path(chemin)
        with chemin.open("rb") as f:
            debut = f.read(8)
        etoile = _lire_pdf(chemin, t, images) if debut.startswith(b"%PDF") else _lire_image(chemin.read_bytes(), t)
    except Exception:  # fichier abîmé : on garde ce qui a pu être lu
        pass
    trouves, dans_image = _marques(t), _marques(images)
    partiel = bool(dans_image) and not trouves  # une image du PDF est marquée, pas le document entier
    trouves += dans_image
    if etoile:
        trouves.append(("possible", "Google (Gemini)", "Une étoile semblable au logo de Gemini est visible en bas à droite de l'image"))
    net = re.sub(r"\s+", " ", unicodedata.normalize("NFKD", (texte or "").replace("’", "'")).encode("ascii", "ignore").decode().lower())
    if m := RE_MENTION.search(net):
        trouves.append(("possible", "", f"Le document contient la mention « {m.group()} »"))
    if m := RE_RESTE.search(net):
        trouves.append(("possible", "", "Le texte contient un reste de réponse d'un assistant comme ChatGPT"))

    if not trouves:
        return {"niveau": "aucune"}
    niveau = max((x[0] for x in trouves), key=NIVEAUX.get)
    return {"niveau": niveau, "confiance": "moyenne" if niveau == "possible" else "élevée",
            "outil": next((o for n, o, _ in sorted(trouves, key=lambda x: -NIVEAUX[x[0]]) if o), ""),
            "partiel": partiel, "indices": list(dict.fromkeys(x[2] for x in trouves))[:5]}


def nettoyer(brut) -> dict | None:
    """Résultat venu de « Mes factures », donc de l'extérieur : seules les valeurs prévues sont gardées."""
    if not isinstance(brut, dict) or str(brut.get("niveau")) not in NIVEAUX:
        return None
    if brut["niveau"] == "aucune":
        return {"niveau": "aucune"}
    return {"niveau": brut["niveau"], "confiance": "moyenne" if brut["niveau"] == "possible" else "élevée",
            "outil": str(brut.get("outil") or "")[:60], "partiel": brut.get("partiel") is True,
            "indices": [str(i)[:200] for i in (brut.get("indices") or [])[:5]] if isinstance(brut.get("indices"), list) else []}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage : python origine_ia.py document")
    import ia_documents
    print(json.dumps(examiner(sys.argv[1], ia_documents.lire_texte(Path(sys.argv[1]))[0]), ensure_ascii=False, indent=2))
