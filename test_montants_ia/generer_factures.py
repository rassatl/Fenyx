"""
Génère de fausses factures pour tester la lecture du montant total.

Trois supports, pour reproduire ce que l'appli recevra :
  - pdf_texte : PDF « natif » avec du texte (comme une facture reçue par e-mail)
  - pdf_scan  : PDF qui ne contient qu'une image (facture papier scannée)
  - photo     : JPEG pris « au téléphone » : penché, sur une table, plus ou moins flou

Deux formats : facture A4 et ticket de caisse. Certaines contiennent des pièges
(remise, total HT affiché, paiement en espèces avec rendu monnaie).

Les vrais montants sont écrits dans verite.json : c'est la référence du test.
Toutes les données sont inventées (magasins fictifs, aucun client réel).

Usage :
  python generer_factures.py                    # 12 factures dans ./factures_test
  python generer_factures.py --nombre 30 --graine 7
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import sys
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image, ImageEnhance, ImageFilter

ICI = Path(__file__).resolve().parent

MAGASINS = {  # magasins fictifs -> (adresse, articles possibles avec fourchette de prix TTC)
    "ÉlectroMaison": ("12 rue des Lilas, 86000 Poitiers", [
        ("Réfrigérateur combiné 300 L", 449, 899), ("Lave-linge 9 kg", 379, 749),
        ("Micro-ondes grill 25 L", 89, 219), ("Extension de garantie 2 ans", 39, 99)]),
    "Meubles Atlantique": ("Zone commerciale du Phare, 33700 Mérignac", [
        ("Canapé 3 places tissu", 599, 1490), ("Table chêne 6 couverts", 349, 899),
        ("Chaise bois (lot de 2)", 89, 199), ("Livraison et montage", 49, 120)]),
    "Le Comptoir Numérique": ("8 place du Marché, 86100 Châtellerault", [
        ("Ordinateur portable 15 pouces", 549, 1299), ("Écran 27 pouces", 179, 399),
        ("Imprimante jet d'encre", 69, 169), ("Housse de protection", 15, 39)]),
    "Literie du Clain": ("45 avenue de Nantes, 86000 Poitiers", [
        ("Matelas 160x200 mousse", 399, 1190), ("Sommier tapissier 160x200", 249, 590),
        ("Oreiller mémoire de forme", 29, 79), ("Couette 240x260", 59, 149)]),
    "Brico Gironde": ("Route de Bordeaux, 33600 Pessac", [
        ("Perceuse visseuse 18 V", 79, 189), ("Escabeau aluminium 5 marches", 49, 109),
        ("Coffret outils 108 pièces", 39, 99), ("Peinture blanche 10 L", 35, 79)]),
}
SUPERMARCHE = ("Marché Frais Vienne", "3 boulevard Solférino, 86000 Poitiers", [
    ("Bouilloire inox", 19, 45), ("Grille-pain 2 fentes", 17, 39), ("Lot 4 serviettes", 12, 29),
    ("Casserole 20 cm", 14, 35), ("Lampe de bureau LED", 15, 39), ("Poêle 28 cm", 16, 42)])


def euros(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").replace(".", ",") + " €"


def prix(rng: random.Random, bas: float, haut: float) -> float:
    return round(rng.uniform(bas, haut), 0) - rng.choice([0.01, 0.05, 0.10, 0.0])


# ---------------------------------------------------------------------------
# Contenu d'une facture
# ---------------------------------------------------------------------------
def tirer_facture(rng: random.Random, n: int, format_: str) -> dict:
    date = dt.date(2025, 1, 1) + dt.timedelta(days=rng.randrange(0, 600))
    if format_ == "ticket":
        magasin, adresse, articles = SUPERMARCHE
        choix = rng.sample(articles, rng.randint(2, 5))
        lignes = [(lib, rng.choice([1, 1, 1, 2]), prix(rng, b, h)) for lib, b, h in choix]
    else:
        magasin = rng.choice(list(MAGASINS))
        adresse, articles = MAGASINS[magasin]
        choix = rng.sample(articles, rng.randint(1, 3))
        lignes = [(lib, 1, prix(rng, b, h)) for lib, b, h in choix]
    brut = round(sum(q * p for _, q, p in lignes), 2)
    remise = round(brut * rng.choice([0.05, 0.10]), 2) if rng.random() < 0.35 else 0.0
    total_ttc = round(brut - remise, 2)
    total_ht = round(total_ttc / 1.2, 2)
    paiement = {"mode": "Carte bancaire"}
    if format_ == "ticket" and rng.random() < 0.5:  # piège : montant donné > total
        donne = float(((int(total_ttc) // 50) + 1) * 50)
        paiement = {"mode": "Espèces", "donne": donne, "rendu": round(donne - total_ttc, 2)}
    return {
        "format": format_, "magasin": magasin, "adresse": adresse, "date": date.isoformat(),
        "numero": f"{'T' if format_ == 'ticket' else 'FA'}-{date:%Y%m}-{rng.randint(1000, 99999)}",
        "lignes": lignes, "brut": brut, "remise": remise, "total_ttc": total_ttc,
        "total_ht": total_ht, "tva": round(total_ttc - total_ht, 2), "paiement": paiement, "rang": n,
    }


# ---------------------------------------------------------------------------
# Mise en page PDF
# ---------------------------------------------------------------------------
def nouvelle_police(pdf: FPDF) -> str:
    polices = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if (polices / "arial.ttf").exists():
        pdf.add_font("Texte", "", str(polices / "arial.ttf"))
        pdf.add_font("Texte", "B", str(polices / "arialbd.ttf") if (polices / "arialbd.ttf").exists()
                     else str(polices / "arial.ttf"))
        return "Texte"
    raise SystemExit("Police Arial introuvable (prévu pour Windows).")


def pdf_facture(f: dict) -> bytes:
    pdf = FPDF(format="A4")
    pdf.set_margins(18, 18, 18)
    pdf.add_page()
    police = nouvelle_police(pdf)
    ligne = dict(new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font(police, "B", 20)
    pdf.cell(0, 10, f["magasin"], **ligne)
    pdf.set_font(police, "", 10)
    pdf.cell(0, 5, f["adresse"], **ligne)
    pdf.cell(0, 5, "SIRET 000 000 000 00000 - TVA FR00000000000 (fictif)", **ligne)
    pdf.ln(8)
    pdf.set_font(police, "B", 16)
    pdf.cell(0, 9, "FACTURE", **ligne)
    pdf.set_font(police, "", 10)
    pdf.cell(0, 5, f"Facture n° {f['numero']}", **ligne)
    pdf.cell(0, 5, f"Date : {dt.date.fromisoformat(f['date']):%d/%m/%Y}", **ligne)
    pdf.cell(0, 5, "Client : M. ou Mme Exemple, 1 rue du Test, 86000 Poitiers", **ligne)
    pdf.ln(6)

    colonnes = [("Désignation", 95), ("Qté", 15), ("P.U. TTC", 32), ("Montant TTC", 32)]
    pdf.set_font(police, "B", 10)
    pdf.set_fill_color(230, 230, 230)
    for titre, l in colonnes:
        pdf.cell(l, 8, titre, border=1, fill=True, align="L" if titre == "Désignation" else "R")
    pdf.ln()
    pdf.set_font(police, "", 10)
    for lib, q, p in f["lignes"]:
        for (titre, l), v in zip(colonnes, [lib, str(q), euros(p), euros(q * p)]):
            pdf.cell(l, 8, v, border=1, align="L" if titre == "Désignation" else "R")
        pdf.ln()
    pdf.ln(4)

    def total(libelle: str, valeur: float, gras: bool = False) -> None:
        pdf.set_font(police, "B" if gras else "", 11 if gras else 10)
        pdf.cell(142, 7, libelle, align="R")
        pdf.cell(32, 7, euros(valeur), align="R", **ligne)

    if f["remise"]:
        total("Sous-total", f["brut"])
        total("Remise fidélité", -f["remise"])
    total("Total HT", f["total_ht"])
    total("TVA 20 %", f["tva"])
    total("Total TTC", f["total_ttc"], gras=True)
    pdf.ln(8)
    pdf.set_font(police, "", 9)
    pdf.multi_cell(0, 5, f"Réglé par {f['paiement']['mode'].lower()} le "
                         f"{dt.date.fromisoformat(f['date']):%d/%m/%Y}. Garantie légale de conformité : 2 ans. "
                         "Pénalités de retard : 3 fois le taux d'intérêt légal.")
    return bytes(pdf.output())


def pdf_ticket(f: dict) -> bytes:
    hauteur = 82 + 9 * len(f["lignes"]) + (14 if f["remise"] else 0) + (14 if "donne" in f["paiement"] else 0)
    pdf = FPDF(format=(80, hauteur))
    pdf.set_margins(5, 5, 5)
    pdf.set_auto_page_break(False)
    pdf.add_page()
    police = nouvelle_police(pdf)
    ligne = dict(new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def deux(gauche: str, droite: str, gras: bool = False, taille: int = 9) -> None:
        pdf.set_font(police, "B" if gras else "", taille)
        pdf.cell(48, 5, gauche)
        pdf.cell(22, 5, droite, align="R", **ligne)

    pdf.set_font(police, "B", 12)
    pdf.cell(0, 6, f["magasin"].upper(), align="C", **ligne)
    pdf.set_font(police, "", 8)
    pdf.multi_cell(0, 4, f["adresse"], align="C", **ligne)
    pdf.cell(0, 4, f"{dt.date.fromisoformat(f['date']):%d/%m/%Y}  14:{f['rang'] % 60:02d}   Caisse 3", align="C", **ligne)
    pdf.cell(0, 4, f"Ticket {f['numero']}", align="C", **ligne)
    pdf.cell(0, 4, "-" * 48, align="C", **ligne)
    for lib, q, p in f["lignes"]:
        deux(lib[:28], euros(q * p))
        if q > 1:
            pdf.set_font(police, "", 7)
            pdf.cell(0, 4, f"   {q} x {euros(p)}", **ligne)
    pdf.cell(0, 4, "-" * 48, align="C", **ligne)
    if f["remise"]:
        deux("SOUS-TOTAL", euros(f["brut"]))
        deux("REMISE CARTE FIDÉLITÉ", "-" + euros(f["remise"]))
    deux("TOTAL TTC", euros(f["total_ttc"]), gras=True, taille=12)
    pdf.ln(2)
    p = f["paiement"]
    if "donne" in p:
        deux("ESPÈCES", euros(p["donne"]))
        deux("RENDU MONNAIE", euros(p["rendu"]))
    else:
        deux("CB SANS CONTACT", euros(f["total_ttc"]))
    pdf.ln(2)
    deux("dont TVA 20 %", euros(f["tva"]), taille=8)
    deux("Total HT", euros(f["total_ht"]), taille=8)
    pdf.ln(3)
    pdf.set_font(police, "", 8)
    pdf.cell(0, 4, f"Nombre d'articles : {sum(q for _, q, _ in f['lignes'])}", align="C", **ligne)
    pdf.cell(0, 4, "Merci de votre visite - A bientôt", align="C", **ligne)
    return bytes(pdf.output())


# ---------------------------------------------------------------------------
# Scan et photo (dégradations)
# ---------------------------------------------------------------------------
def en_image(pdf: bytes, echelle: float = 2.0) -> Image.Image:
    doc = pdfium.PdfDocument(pdf)
    try:
        return doc[0].render(scale=echelle).to_pil().convert("RGB")
    finally:
        doc.close()


def bruit(image: Image.Image, rng: random.Random, force: int) -> Image.Image:
    grain = Image.effect_noise(image.size, force).convert("RGB")
    return Image.blend(image, grain, 0.08)


def faire_scan(pdf: bytes, rng: random.Random) -> bytes:
    """PDF sans texte : une image en niveaux de gris, un peu penchée et bruitée."""
    image = en_image(pdf, 2.0).convert("L").convert("RGB")
    image = image.rotate(rng.uniform(-1.5, 1.5), expand=True, fillcolor="white", resample=Image.BICUBIC)
    image = bruit(image, rng, 40)
    sortie = BytesIO()
    image.convert("L").save(sortie, "PDF", resolution=150.0)
    return sortie.getvalue()


def faire_photo(pdf: bytes, rng: random.Random, difficulte: str, ticket: bool) -> bytes:
    """Photo « au téléphone » : sur une table, penchée, éclairage inégal, flou selon la difficulté."""
    image = en_image(pdf, 2.4)
    if ticket:  # papier thermique pâli
        image = ImageEnhance.Contrast(image).enhance(0.55 if difficulte != "nette" else 0.8)
    angle = {"nette": 2, "moyenne": 5, "difficile": 9}[difficulte]
    image = image.rotate(rng.uniform(-angle, angle), expand=True, fillcolor=(120, 90, 60),
                         resample=Image.BICUBIC)
    marge = int(min(image.size) * 0.12)
    fond = Image.new("RGB", (image.width + 2 * marge, image.height + 2 * marge), (120, 90, 60))
    fond.paste(image, (marge + rng.randint(-marge // 2, marge // 2), marge + rng.randint(-marge // 2, marge // 2)))
    # éclairage inégal : un dégradé sombre d'un côté
    ombre = Image.linear_gradient("L").rotate(rng.choice([0, 90, 180, 270])).resize(fond.size)
    sombre = ImageEnhance.Brightness(fond).enhance(0.55)
    fond = Image.composite(fond, sombre, ombre.point(lambda v: 110 + v * 145 // 255))
    fond.thumbnail({"nette": (2400, 2400), "moyenne": (1800, 1800), "difficile": (1300, 1300)}[difficulte])
    flou = {"nette": 0.4, "moyenne": 1.2, "difficile": 2.2}[difficulte]
    fond = fond.filter(ImageFilter.GaussianBlur(flou))
    fond = bruit(fond, rng, 30)
    sortie = BytesIO()
    fond.save(sortie, "JPEG", quality={"nette": 88, "moyenne": 75, "difficile": 60}[difficulte])
    return sortie.getvalue()


# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Génère de fausses factures de test.")
    parser.add_argument("--nombre", type=int, default=12)
    parser.add_argument("--graine", type=int, default=42, help="même graine = mêmes factures")
    parser.add_argument("--dossier", type=Path, default=ICI / "factures_test")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    rng = random.Random(args.graine)
    args.dossier.mkdir(parents=True, exist_ok=True)
    for ancien in list(args.dossier.glob("*.pdf")) + list(args.dossier.glob("*.jpg")):
        ancien.unlink()

    supports = ["pdf_texte", "pdf_scan", "photo"]
    difficultes = ["nette", "moyenne", "difficile"]
    verite = {}
    nb_photos = 0
    for i in range(args.nombre):
        format_ = "ticket" if i % 3 == 1 else "facture"
        support = supports[(i + i // 3) % 3]  # mélange formats et supports
        f = tirer_facture(rng, i, format_)
        pdf = pdf_ticket(f) if format_ == "ticket" else pdf_facture(f)
        base = f"{i + 1:02d}_{format_}_{support}"
        difficulte = None
        if support == "pdf_texte":
            nom, contenu = base + ".pdf", pdf
        elif support == "pdf_scan":
            nom, contenu = base + ".pdf", faire_scan(pdf, rng)
        else:
            difficulte = difficultes[nb_photos % 3]
            nb_photos += 1
            nom, contenu = f"{base}_{difficulte}.jpg", faire_photo(pdf, rng, difficulte, format_ == "ticket")
        (args.dossier / nom).write_bytes(contenu)
        verite[nom] = {"total_ttc": f["total_ttc"], "magasin": f["magasin"], "date": f["date"],
                       "format": format_, "support": support, "difficulte": difficulte,
                       "pieges": [p for p, ok in (("remise", f["remise"]), ("especes_rendu", "donne" in f["paiement"])) if ok]}
        print(f"  {nom:45s} {euros(f['total_ttc']):>12s}")

    (args.dossier / "verite.json").write_text(json.dumps(verite, ensure_ascii=False, indent=2), encoding="utf-8")
    total = sum(v["total_ttc"] for v in verite.values())
    print(f"\n{len(verite)} factures dans {args.dossier}")
    print(f"Total réel de toutes les factures : {euros(total)}")


if __name__ == "__main__":
    main()
