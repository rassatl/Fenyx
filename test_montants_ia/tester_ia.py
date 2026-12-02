"""
Teste la lecture du montant total des factures, avec la cascade prévue pour l'appli :

  1. PDF avec du texte -> texte extrait par pypdf + detecter_montant() de l'appli (gratuit)
  2. PDF scanné ou photo -> image envoyée à une IA qui lit les images

puis compare chaque montant à la vérité (verite.json) et calcule le total de toutes les factures.

Trois fournisseurs d'IA possibles (--fournisseur) :
  - mistral : payant, hébergé en France.            Clé : $env:MISTRAL_API_KEY
  - gemini  : offre gratuite de Google (aistudio.google.com/apikey). Clé : $env:GEMINI_API_KEY
              Offre gratuite = Google peut réutiliser les données : réservé aux FAUSSES factures.
  - ollama  : modèle installé sur cet ordinateur (https://ollama.com), gratuit, rien ne sort du PC.
              Préparer une fois :  ollama pull gemma3:4b
Saisir une clé sans l'afficher :  $env:GEMINI_API_KEY = Read-Host "Clé" -MaskInput
La clé n'est jamais écrite dans un fichier.

Prérequis : les factures de test (python generer_factures.py).

Usage :
  python tester_ia.py                          # Gemini (choix par défaut) : texte d'abord, IA pour le reste
  python tester_ia.py --fournisseur mistral    # Mistral (payant)
  python tester_ia.py --fournisseur ollama --modele qwen2.5vl:3b
  python tester_ia.py --tout-ia                # IA sur tout, même les PDF avec texte (pour comparer)
  python tester_ia.py --sans-ia                # aucune requête : montre seulement ce que lit le texte
  python tester_ia.py --modele gemini-3.5-flash-lite   # autre modèle (quota du jour atteint)
  python tester_ia.py --dossier "C:\\chemin\\vers\\mes\\photos"   # vos propres fichiers (sans vérité)

Les données de test sont inventées : on peut les envoyer à une IA en ligne sans risque.
Avec de vraies factures, l'image part chez le fournisseur (sous-traitant au sens du RGPD) :
jamais avec l'offre gratuite de Gemini.
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps
from pypdf import PdfReader

ICI = Path(__file__).resolve().parent
for _dossier in (ICI.parent, ICI.parent / "Mes factures"):  # racine du dépôt Fényx, ou dossier de l'appli
    if (_dossier / "tableau_de_bord.py").exists():
        sys.path.insert(0, str(_dossier))
        break
try:  # la même fonction que l'appli, pour tester la vraie route « texte »
    from tableau_de_bord import detecter_montant
except ImportError:
    detecter_montant = None

# Trois fournisseurs, tous appelés avec le même format de requête (« chat completions »)
FOURNISSEURS = {
    "mistral": {"url": "https://api.mistral.ai/v1/chat/completions", "variable_cle": "MISTRAL_API_KEY",
                "modele": "mistral-small-latest", "image_objet": False, "json": True, "delai": 120,
                "console": "https://admin.mistral.ai/subscription"},
    "gemini": {"url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
               "variable_cle": "GEMINI_API_KEY", "modele": "gemini-flash-lite-latest", "image_objet": True,
               "json": False, "delai": 120, "console": "https://aistudio.google.com/apikey"},
    "ollama": {"url": "http://localhost:11434/v1/chat/completions", "variable_cle": None,
               "modele": "gemma3:4b", "image_objet": True, "json": True, "delai": 900},  # CPU : lent
}
MIN_CARACTERES = 50   # en dessous, le PDF est considéré comme scanné
TOLERANCE = 0.01      # écart accepté entre montant lu et montant réel (€)

CONSIGNE = """Tu lis une facture ou un ticket de caisse français.
Réponds UNIQUEMENT avec un objet JSON de cette forme :
{"magasin": texte ou null, "date": "AAAA-MM-JJ" ou null, "total_ttc": nombre ou null,
 "montants_articles": [nombres], "lisible": true ou false, "commentaire": texte court}

Règles :
- total_ttc = le montant total TTC réellement payé pour l'achat, remises déduites.
- Ce n'est PAS le total HT, PAS la TVA, PAS le montant donné en espèces, PAS le rendu monnaie.
- Nombre avec un point décimal, sans espace ni symbole : 1079.95
- montants_articles = le montant de chaque ligne d'article, avant remise.
- Si le total n'est pas clairement lisible, mets null et lisible=false. N'invente jamais un chiffre."""


# ---------------------------------------------------------------------------
# Préparation des fichiers
# ---------------------------------------------------------------------------
def texte_pdf(chemin: Path) -> str:
    try:
        lecteur = PdfReader(str(chemin), strict=False)
        return "\n".join((p.extract_text() or "") for p in lecteur.pages[:3])
    except Exception:
        return ""


def image_pdf(chemin: Path) -> Image.Image:
    doc = pdfium.PdfDocument(str(chemin))
    try:
        page = doc[0]
        largeur = page.get_size()[0] or 595
        return page.render(scale=2000 / largeur).to_pil().convert("RGB")  # ≈ 2000 px de large
    finally:
        doc.close()


def preparer_image(image: Image.Image, max_px: int) -> bytes:
    """Redresse selon l'EXIF, réduit, puis réenregistre en JPEG SANS métadonnées (ni GPS, ni appareil)."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((max_px, max_px))
    sortie = BytesIO()
    image.save(sortie, "JPEG", quality=85)  # aucun paramètre exif= : les métadonnées ne sont pas recopiées
    return sortie.getvalue()


# ---------------------------------------------------------------------------
# Appel à l'IA (API REST « chat completions », sans SDK)
# ---------------------------------------------------------------------------
def diagnostic_cle(cle: str) -> str:
    """Décrit la clé sans jamais l'afficher en entier."""
    remarques = []
    if re.search(r"cle|collez|votre|exemple|xxx|faux", cle, re.IGNORECASE):
        remarques.append("c'est le texte d'exemple de la commande, pas votre vraie clé")
    if re.search(r"\s", cle):
        remarques.append("la clé contient un espace ou un retour à la ligne")
    if len(cle) < 20:
        remarques.append(f"clé trop courte ({len(cle)} caractères)")
    debut = f"{cle[:3]}…{cle[-2:]}" if len(cle) > 8 else "(trop courte)"
    return (f"Clé lue : {debut}, {len(cle)} caractères. "
            + ("Problème probable : " + " ; ".join(remarques) + "." if remarques else "Format plausible."))


class QuotaEpuise(Exception):
    """Quota journalier de l'offre gratuite atteint : on arrête et on affiche ce qui a déjà été lu."""


def appeler_ia(jpeg: bytes, cle: str, modele: str, fournisseur: str, essais: int = 5) -> tuple[dict, dict]:
    conf = FOURNISSEURS[fournisseur]
    image = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    corps = {
        "model": modele,
        "temperature": 0,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": CONSIGNE},
            {"type": "image_url", "image_url": {"url": image} if conf["image_objet"] else image},
        ]}],
    }
    if conf["json"]:
        corps["response_format"] = {"type": "json_object"}
    entetes = {"Content-Type": "application/json", "Accept": "application/json"}
    if cle:
        entetes["Authorization"] = f"Bearer {cle}"
    requete = urllib.request.Request(conf["url"], data=json.dumps(corps).encode(), method="POST", headers=entetes)
    nom = fournisseur.capitalize()
    for essai in range(essais):
        try:
            with urllib.request.urlopen(requete, timeout=conf["delai"]) as r:
                reponse = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            complet = e.read().decode(errors="replace")
            detail = complet[:300]
            if e.code == 429 and re.search(r"per ?day|PerDay", complet):  # quota du jour : inutile d'insister
                attente = re.search(r"retry in ((?:\d+h)?(?:\d+m)?)", complet)
                raise QuotaEpuise(f"quota journalier de {nom} atteint pour « {modele} »"
                                  + (f" (retour dans {attente.group(1)})" if attente else "")
                                  + " : essayez un autre modèle avec --modele, ou demain")
            if e.code in (429, 500, 502, 503) and essai < essais - 1:  # limite de débit ou panne passagère
                time.sleep(2 ** (essai + 2))  # 4, 8, 16, 32 s : les offres gratuites limitent le nombre de requêtes
                continue
            if e.code == 402:
                raise SystemExit(f"{nom} refuse l'accès faute d'abonnement ou de budget (402).\n"
                                 f"Réponse : {detail}\nÀ régler sur : {conf.get('console', '')}")
            if e.code in (401, 403):
                raise SystemExit(f"Clé API refusée par {nom} ({e.code}).\nRéponse : {detail}\n{diagnostic_cle(cle)}")
            if e.code == 404 and fournisseur == "ollama":
                raise SystemExit(f"Modèle « {modele} » absent d'Ollama. Téléchargez-le :  ollama pull {modele}")
            raise RuntimeError(f"HTTP {e.code} : {detail}") from None
        except urllib.error.URLError as e:
            if fournisseur == "ollama":
                raise SystemExit("Ollama ne répond pas sur localhost:11434. Installez-le (https://ollama.com) "
                                 "et vérifiez qu'il est lancé.") from None
            raise RuntimeError(f"connexion impossible : {e.reason}") from None
    contenu = reponse["choices"][0]["message"]["content"] or ""
    trouve = re.search(r"\{.*\}", contenu, re.DOTALL)  # le JSON, même entouré de texte ou de ```json
    if not trouve:
        raise RuntimeError(f"réponse sans JSON : {contenu[:120]!r}")
    return json.loads(trouve.group(0)), reponse.get("usage") or {}


def en_nombre(valeur) -> float | None:
    if isinstance(valeur, (int, float)):
        return round(float(valeur), 2)
    if isinstance(valeur, str):  # au cas où le modèle répond « 1 079,95 € »
        propre = re.sub(r"[^\d,.-]", "", valeur).replace(",", ".")
        if propre.count(".") > 1:
            propre = propre.replace(".", "", propre.count(".") - 1)
        try:
            return round(float(propre), 2)
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------
def euros(v: float | None) -> str:
    return "—" if v is None else f"{v:,.2f}".replace(",", " ").replace(".", ",") + " €"


def main() -> None:
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Teste la lecture du montant total par texte puis par IA.")
    parser.add_argument("--dossier", type=Path, default=ICI / "factures_test")
    parser.add_argument("--fournisseur", choices=list(FOURNISSEURS), default="gemini",
                        help="mistral (payant), gemini (offre gratuite) ou ollama (local, gratuit)")
    parser.add_argument("--modele", default=None, help="modèle qui lit les images (défaut : selon le fournisseur)")
    parser.add_argument("--tout-ia", action="store_true", help="envoie aussi les PDF avec texte à l'IA")
    parser.add_argument("--sans-ia", action="store_true", help="n'appelle aucune IA")
    parser.add_argument("--max-px", type=int, default=1600, help="taille maximale de l'image envoyée")
    parser.add_argument("--prix-entree", type=float, default=0.10, help="$ par million de jetons en entrée (à vérifier)")
    parser.add_argument("--prix-sortie", type=float, default=0.30, help="$ par million de jetons en sortie (à vérifier)")
    args = parser.parse_args()

    conf = FOURNISSEURS[args.fournisseur]
    args.modele = args.modele or conf["modele"]
    variable = conf["variable_cle"]
    cle = os.environ.get(variable, "").strip().strip("\"'").strip() if variable else ""  # guillemets collés
    if not args.sans_ia and variable and not cle:
        sys.exit(f"Variable {variable} absente.\nPowerShell :  $env:{variable} = Read-Host \"Clé\" -MaskInput\n"
                 "(ou lancez avec --sans-ia pour tester seulement la lecture du texte)")
    if args.fournisseur != "mistral" and args.prix_entree == 0.10:
        args.prix_entree = args.prix_sortie = 0.0  # gratuit (offre gratuite ou calcul local)
    if detecter_montant is None:
        print("Attention : detecter_montant() de l'appli introuvable, la route « texte » est désactivée.\n")

    try:
        verite = json.loads((args.dossier / "verite.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        verite = {}
    fichiers = sorted(p for p in args.dossier.iterdir()
                      if p.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png"))
    if not fichiers:
        sys.exit(f"Aucun fichier dans {args.dossier}. Lancez d'abord : python generer_factures.py")

    resultats, jetons_entree, jetons_sortie = [], 0, 0
    print(f"Fournisseur : {args.fournisseur}   Modèle : {args.modele}   Dossier : {args.dossier}\n")
    print(f"{'Fichier':44s} {'Méthode':8s} {'Lu':>12s} {'Réel':>12s}  {'':4s} Temps")
    for chemin in fichiers:
        attendu = verite.get(chemin.name, {}).get("total_ttc")
        ligne = {"fichier": chemin.name, "methode": "", "montant": None, "attendu": attendu,
                 "ok": "", "secondes": 0.0, "reponse_ia": "", "remarque": ""}
        debut = time.perf_counter()
        try:
            texte = texte_pdf(chemin) if chemin.suffix.lower() == ".pdf" else ""
            if len(texte.strip()) >= MIN_CARACTERES and not args.tout_ia and detecter_montant:
                ligne["methode"] = "texte"
                ligne["montant"] = detecter_montant(texte)
            elif args.sans_ia:
                ligne["methode"] = "—"
                ligne["remarque"] = "image : IA désactivée"
            else:
                ligne["methode"] = "IA"
                image = image_pdf(chemin) if chemin.suffix.lower() == ".pdf" else Image.open(chemin)
                reponse, usage = appeler_ia(preparer_image(image, args.max_px), cle, args.modele, args.fournisseur)
                jetons_entree += usage.get("prompt_tokens", 0)
                jetons_sortie += usage.get("completion_tokens", 0)
                ligne["reponse_ia"] = json.dumps(reponse, ensure_ascii=False)
                ligne["montant"] = en_nombre(reponse.get("total_ttc"))
                articles = [en_nombre(m) for m in reponse.get("montants_articles") or []]
                articles = [a for a in articles if a is not None]
                if ligne["montant"] is not None and articles and sum(articles) + TOLERANCE < ligne["montant"]:
                    ligne["remarque"] = "incohérent : total > somme des articles"
                elif reponse.get("lisible") is False:
                    ligne["remarque"] = "jugé illisible par l'IA"
        except RuntimeError as e:
            ligne["remarque"] = f"erreur : {e}"
        except QuotaEpuise as e:
            print(f"\nArrêt : {e}.")
            break
        ligne["secondes"] = round(time.perf_counter() - debut, 1)
        if ligne["remarque"].startswith("erreur"):
            ligne["ok"] = "ERR"  # requête échouée : ni juste ni faux, exclue des taux de réussite
        elif attendu is not None and ligne["methode"] != "—":
            ligne["ok"] = "OK" if ligne["montant"] is not None and abs(ligne["montant"] - attendu) <= TOLERANCE else "FAUX"
        resultats.append(ligne)
        print(f"{chemin.name:44s} {ligne['methode']:8s} {euros(ligne['montant']):>12s} {euros(attendu):>12s}  "
              f"{ligne['ok']:4s} {ligne['secondes']:.1f}s  {ligne['remarque']}")

    # -- bilan ---------------------------------------------------------------------
    lus = [r for r in resultats if r["montant"] is not None]
    total_lu = round(sum(r["montant"] for r in lus), 2)
    print("\n" + "-" * 90)
    print(f"Total de toutes les factures, lu  : {euros(total_lu)}   ({len(lus)}/{len(resultats)} montants trouvés)")
    if verite:
        total_reel = round(sum(v["total_ttc"] for v in verite.values()), 2)
        print(f"Total de toutes les factures, réel : {euros(total_reel)}   écart : {euros(round(total_lu - total_reel, 2))}")
        for methode in ("texte", "IA"):
            lot = [r for r in resultats if r["methode"] == methode and r["ok"] in ("OK", "FAUX")]
            if lot:
                bons = sum(r["ok"] == "OK" for r in lot)
                print(f"  Route {methode:5s} : {bons}/{len(lot)} montants exacts")
        par_support: dict[str, list] = {}
        for r in resultats:
            v = verite.get(r["fichier"])
            if v and r["ok"] in ("OK", "FAUX"):
                cle_support = v["support"] + (f" ({v['difficulte']})" if v.get("difficulte") else "")
                par_support.setdefault(cle_support, []).append(r["ok"] == "OK")
        for s, oks in sorted(par_support.items()):
            print(f"    {s:22s} {sum(oks)}/{len(oks)}")
    if jetons_entree or jetons_sortie:
        cout = jetons_entree / 1e6 * args.prix_entree + jetons_sortie / 1e6 * args.prix_sortie
        nb_ia = sum(r["methode"] == "IA" for r in resultats)
        print(f"\nJetons : {jetons_entree} en entrée, {jetons_sortie} en sortie -> environ {cout:.4f} $ "
              f"({cout / max(nb_ia, 1) * 1000:.2f} $ pour 1 000 images) — tarifs à vérifier chez le fournisseur")

    if not resultats:
        return
    sortie = args.dossier / "resultats.csv"
    with sortie.open("w", newline="", encoding="utf-8-sig") as f:
        ecrivain = csv.DictWriter(f, fieldnames=list(resultats[0]), delimiter=";")
        ecrivain.writeheader()
        ecrivain.writerows(resultats)
    print(f"\nDétail (dont la réponse brute de l'IA) : {sortie}")


if __name__ == "__main__":
    main()
