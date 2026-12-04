"""Personnes, boutiques, factures et pièces inventées pour la démonstration, et fausse boîte Gmail."""
from __future__ import annotations

import datetime as dt
import io
import logging
import sys
import time
from email.message import EmailMessage
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFilter, ImageFont

logging.getLogger("fontTools").setLevel(logging.ERROR)
ADRESSE = "ines.m@example.com"
INCENDIE = dt.date(2026, 11, 26)  # date écrite dans « Déclaration de sinistre.pdf »
MENTION = "Document fictif créé pour une démonstration - sans valeur"

# (il y a n jours, boutique, objet de l'e-mail, nom du PDF, titre, [(article, prix)])
F = "FACTURE"
EMAILS = [
    (655, "Planète Informatique", "Votre facture d'achat", "Facture PI-20418.pdf", F, [("Ordinateur portable 15 pouces 16 Go", 649.00), ("Souris sans fil", 19.90)]),
    (610, "Électro Maison", "Merci pour votre commande", "Facture EM-7731.pdf", F, [("Four micro-ondes 20 L", 89.90), ("Bouilloire électrique inox", 29.90)]),
    (590, "Électro Maison", "Votre devis", "Devis EM-D552.pdf", "DEVIS", [("Réfrigérateur 250 L", 449.00)]),
    (540, "Vélo Passion", "Facture de votre vélo", "Facture VP-1189.pdf", F, [("Vélo de ville 28 pouces", 299.00)]),
    (480, "Maison Douce", "Votre facture", "Facture MD-30922.pdf", F, [("Couette 140x200 chaude", 49.90), ("Parure de draps coton", 39.90)]),
    (455, "Trajets & Cie", "Votre billet de train", "Billet Poitiers-Paris.pdf", "BILLET DE TRAIN", [("Poitiers - Paris, 2e classe", 34.00)]),
    (400, "Mobile Plus", "Votre facture d'achat", "Facture MP-5567.pdf", F, [("Smartphone 128 Go noir", 349.00)]),
    (345, "Vestiaire Poitevin", "Facture de votre commande", "Facture VP-88120.pdf", F, [("Manteau d'hiver femme", 129.00), ("Chaussures de ville cuir", 79.90)]),
    (300, "Allô Forfait", "Votre facture mensuelle", "Facture forfait mobile.pdf", F, [("Forfait mobile 80 Go", 12.99)]),
    (270, "Mélodie Musique", "Votre facture", "Facture MM-0412.pdf", F, [("Guitare folk acoustique", 119.00)]),
    (230, "Bureau & Co", "Facture de votre commande", "Facture BC-6604.pdf", F, [("Bureau droit 120 cm", 69.90), ("Chaise de bureau pivotante", 54.90)]),
    (200, "Bureau & Co", "Conditions générales de vente", "CGV 2026.pdf", "CONDITIONS GÉNÉRALES DE VENTE", []),
    (150, "Beauté Claire", "Votre facture", "Facture BCL-2290.pdf", F, [("Sèche-cheveux ionique 2000 W", 34.90)]),
    (90, "Planète Informatique", "Votre facture d'achat", "Facture PI-31877.pdf", F, [("Casque audio bluetooth", 59.90)]),
]


def euros(v: float) -> str:
    return f"{v:,.2f} €".replace(",", " ").replace(".", ",")


def _pdf() -> FPDF:
    p = FPDF()
    p.add_font("S", "", r"C:\Windows\Fonts\segoeui.ttf")
    p.add_font("S", "B", r"C:\Windows\Fonts\segoeuib.ttf")
    p.set_auto_page_break(False)
    p.add_page()
    return p


def _pied(p: FPDF) -> bytes:
    p.set_xy(10, 280)
    p.set_font("S", "", 9)
    p.set_text_color(120)
    p.cell(190, 6, MENTION, align="C")
    return bytes(p.output())


def facture(boutique: str, titre: str, nom: str, date: dt.date, articles: list) -> bytes:
    p = _pdf()
    p.set_fill_color(*[(15, 79, 168), (29, 106, 72), (150, 70, 20), (95, 50, 130)][sum(map(ord, boutique)) % 4])
    p.rect(0, 0, 210, 34, "F")
    p.set_text_color(255)
    p.set_font("S", "B", 24)
    p.set_xy(15, 10)
    p.cell(0, 14, boutique)
    p.set_text_color(20)
    p.set_xy(15, 48)
    p.set_font("S", "B", 20)
    p.cell(0, 10, titre)
    p.set_font("S", "", 11)
    p.set_xy(15, 62)
    numero = nom.removesuffix(".pdf").split(" ")[-1]
    entete = [f"Date : {date:%d/%m/%Y}"] + ([f"Facture n° {numero}"] if titre == F else []) + ["Client : Inès M.", "86000 Poitiers"]
    for ligne in entete:
        p.set_x(15)
        p.cell(0, 6.5, ligne, new_x="LMARGIN", new_y="NEXT")
    if not articles:
        p.set_xy(15, 100)
        p.multi_cell(180, 7, "Article 1. Les présentes conditions s'appliquent à toutes les ventes.\n"
                             "Article 2. Le client dispose d'un délai de quatorze jours pour se rétracter.")
        return _pied(p)
    y = 102
    p.set_font("S", "B", 11)
    p.set_fill_color(238, 243, 250)
    p.rect(15, y, 180, 10, "F")
    p.set_xy(18, y)
    p.cell(110, 10, "Désignation")
    p.cell(25, 10, "Quantité", align="C")
    p.cell(39, 10, "Prix TTC", align="R")
    p.set_font("S", "", 11)
    for article, prix in articles:
        y += 11
        p.set_xy(18, y)
        p.cell(110, 10, article)
        p.cell(25, 10, "1", align="C")
        p.cell(39, 10, euros(prix), align="R")
    p.set_font("S", "B", 14)
    p.set_xy(18, y + 16)
    p.cell(174, 10, f"Total TTC : {euros(sum(a[1] for a in articles))}", align="R")
    return _pied(p)


def emails() -> list[bytes]:
    sortie = []
    for jours, boutique, sujet, nom, titre, articles in EMAILS:
        date = dt.datetime.now() - dt.timedelta(days=jours)
        m = EmailMessage()
        domaine = "".join(c for c in boutique.lower() if c.isascii() and c.isalpha())
        m["From"], m["To"], m["Subject"] = f'"{boutique}" <factures@{domaine}.example>', ADRESSE, sujet
        m["Date"] = date.astimezone()
        m.set_content("Bonjour Inès,\n\nVeuillez trouver votre document en pièce jointe.")
        m.add_attachment(facture(boutique, titre, nom, date.date(), articles), maintype="application", subtype="pdf", filename=nom)
        sortie.append(m.as_bytes())
    return sortie


class FausseBoite:
    """Répond à la place de Gmail : même dialogue, mais aucun accès à internet."""
    _messages: list[bytes] = []
    pause = 0.45  # secondes par e-mail, pour qu'on voie la recherche avancer

    def __init__(self, *args, **kwargs):
        if not FausseBoite._messages:
            FausseBoite._messages = emails()

    def login(self, *args):
        time.sleep(2 * self.pause)

    def logout(self):
        pass

    def select(self, *args, **kwargs):
        return "OK", [b""]

    def list(self):
        return "OK", [b'(\\All) "/" "Tous les messages"']

    def uid(self, commande, *args):
        if commande == "SEARCH":
            time.sleep(self.pause)
            bornes = {}
            for mot in self.literal.decode().split():
                cle, _, valeur = mot.partition(":")
                if cle in ("after", "before"):
                    bornes[cle] = dt.datetime.strptime(valeur, "%Y/%m/%d").date()
            trouves = []
            for i, e in enumerate(EMAILS, 1):
                jour = dt.date.today() - dt.timedelta(days=e[0])
                if bornes.get("after", jour) <= jour and ("before" not in bornes or jour < bornes["before"]):
                    trouves.append(str(i))
            return "OK", [" ".join(trouves).encode()]
        if "MSGID" in args[1]:
            return "OK", [f"{u} (X-GM-MSGID 90{u} UID {u})".encode() for u in args[0].split(",")]
        time.sleep(self.pause)
        return "OK", [(b"1", self._messages[int(args[0]) - 1])]


def _piece(titre: str, lignes: list[str]) -> bytes:
    p = _pdf()
    p.set_font("S", "B", 22)
    p.set_text_color(16, 38, 77)
    p.set_xy(20, 25)
    p.cell(0, 12, titre)
    p.set_text_color(20)
    p.set_font("S", "", 13)
    p.set_xy(20, 50)
    for ligne in lignes:
        p.set_x(20)
        p.cell(0, 10, ligne, new_x="LMARGIN", new_y="NEXT")
    p.set_text_color(225, 190, 190)
    p.set_font("S", "B", 60)
    with p.rotation(35, 105, 180):
        p.set_xy(25, 170)
        p.cell(160, 25, "SPÉCIMEN", align="C")
    return _pied(p)


def photo(chemin: Path) -> None:
    """Dessin simple d'un bureau brûlé. À remplacer par une vraie photo si vous en avez une."""
    im = Image.new("RGB", (1600, 1200), "#8b8378")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 820, 1600, 1200), fill="#5a4a3b")
    suie = Image.new("L", im.size, 0)
    s = ImageDraw.Draw(suie)
    for x, y, r in ((800, 330, 430), (560, 170, 300), (1050, 130, 330), (800, 760, 260)):
        s.ellipse((x - r, y - r, x + r, y + r), fill=215)
    im.paste("#17130f", mask=suie.filter(ImageFilter.GaussianBlur(95)))
    d = ImageDraw.Draw(im)
    d.rectangle((260, 760, 1340, 815), fill="#33261b")
    d.rectangle((320, 815, 375, 1120), fill="#2b2017")
    d.rectangle((1225, 815, 1280, 1120), fill="#2b2017")
    d.polygon([(590, 440), (1010, 425), (1030, 700), (580, 705)], fill="#2c2d30")
    d.polygon([(615, 465), (985, 450), (1002, 675), (604, 680)], fill="#0c0d10")
    d.line([(700, 455), (770, 560), (735, 600), (830, 679)], fill="#8d9299", width=5)
    d.line([(770, 560), (900, 520), (990, 560)], fill="#8d9299", width=4)
    d.polygon([(580, 705), (1030, 700), (1120, 765), (500, 765)], fill="#3d3e42")
    for k in range(11):
        d.rectangle((560 + k * 45, 722, 592 + k * 45, 738), fill="#1b1c1f")
    im.filter(ImageFilter.GaussianBlur(1.2)).save(chemin, quality=90)


def photo_avant(chemin: Path) -> None:
    """Dessin du bureau intact, avec une étiquette « créé par ChatGPT » fabriquée ici : l'image ne vient pas d'une IA."""
    im = Image.linear_gradient("L").resize((1600, 1200)).convert("RGB")
    im = Image.blend(im, Image.new("RGB", im.size, "#e9dcc6"), 0.82)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 880, 1600, 1200), fill="#b98d5f")
    d.rectangle((130, 130, 480, 560), fill="#fdfdfb")
    d.rectangle((155, 155, 455, 535), fill="#a9d3ee")
    d.line([(305, 155), (305, 535)], fill="#fdfdfb", width=16)
    d.rectangle((260, 760, 1340, 815), fill="#8a5a33")
    d.rectangle((320, 815, 375, 1120), fill="#74492a")
    d.rectangle((1225, 815, 1280, 1120), fill="#74492a")
    d.rounded_rectangle((590, 430, 1020, 705), 14, fill="#2c2d30")
    d.rectangle((610, 450, 1000, 685), fill="#3f7fc4")
    d.polygon([(580, 705), (1030, 705), (1110, 762), (500, 762)], fill="#9a9ca1")
    d.rectangle((1180, 660, 1270, 760), fill="#c2543d")
    d.ellipse((1130, 470, 1320, 680), fill="#4f8a4c")
    tampon = io.BytesIO()
    im.filter(ImageFilter.GaussianBlur(1.2)).save(tampon, "JPEG", quality=90)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "jeu_de_test"))
    import tester_origine as etiquettes
    chemin.write_bytes(etiquettes.c2pa_jpeg(tampon.getvalue(), etiquettes.c2pa("trainedAlgorithmicMedia", "ChatGPT"), 150))


def _police(taille: int, gras: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype("arialbd.ttf" if gras else "arial.ttf", taille)


def photo_carte(chemin: Path) -> None:
    """Fausse carte d'identité photographiée sur une table : une image, que seul l'OCR peut lire."""
    carte = Image.new("RGB", (1000, 640), "#dfe7f0")
    d = ImageDraw.Draw(carte)
    d.text((40, 30), "RÉPUBLIQUE FRANÇAISE", fill="#14285a", font=_police(30, True))
    d.text((40, 75), "CARTE NATIONALE D'IDENTITÉ", fill="#14285a", font=_police(30, True))
    d.rectangle((40, 140, 290, 460), fill="#bec3cd")
    d.ellipse((115, 195, 215, 315), fill="#8f97a5")
    d.pieslice((70, 330, 260, 590), 180, 360, fill="#8f97a5")
    for i, (k, v) in enumerate((("Nom", "M. (SPÉCIMEN)"), ("Prénoms", "Inès"), ("Sexe", "F"), ("Date de naissance", "04 05 2003"), ("Lieu de naissance", "POITIERS (86)"))):
        d.text((330, 140 + i * 64), k, fill="#5a5a6e", font=_police(19))
        d.text((330, 163 + i * 64), v, fill="#0a0a0a", font=_police(28, True))
    d.text((40, 560), MENTION, fill="#5a5a6e", font=_police(24))
    table = Image.new("RGB", (1300, 940), "#6e5a46")
    table.paste(carte, (150, 150))
    table.rotate(-3, resample=Image.Resampling.BICUBIC, fillcolor="#6e5a46").filter(ImageFilter.GaussianBlur(0.8)).save(chemin, quality=85)


def scan_releve(chemin: Path) -> None:
    """Faux relevé de compte scanné (PDF sans texte), envoyé par erreur à la place du RIB."""
    mois = dt.date.today().replace(day=1) - dt.timedelta(days=1)
    im = Image.new("L", (1240, 1754), 250)
    d = ImageDraw.Draw(im)
    d.text((90, 90), "Banque Exemple", fill=25, font=_police(40, True))
    d.text((90, 150), "RELEVÉ DE COMPTE", fill=25, font=_police(34, True))
    d.text((90, 205), f"Du 01/{mois:%m/%Y} au {mois:%d/%m/%Y} - Compte courant de Inès M.", fill=25, font=_police(25))
    for i, ligne in enumerate((("Date", "Libellé de l'opération", "Débit", "Crédit"), ("03", "Carte - Supermarché", "42,18", ""), ("05", "Virement - Bourse", "", "480,00"),
                               ("12", "Prélèvement - Loyer", "395,00", ""), ("21", "Carte - Librairie", "18,50", ""))):
        for x, mot in zip((90, 240, 800, 1000), ligne):
            d.text((x, 300 + i * 48), f"{mot}/{mois:%m}" if i and x == 90 else mot, fill=25, font=_police(25, not i))
    d.text((90, 590), "Ancien solde : 312,40 €     Nouveau solde : 336,72 €", fill=25, font=_police(26, True))
    d.text((90, 1670), MENTION, fill=120, font=_police(20))
    im.rotate(0.6, resample=Image.Resampling.BICUBIC, fillcolor=250).filter(ImageFilter.GaussianBlur(0.5)).save(chemin, "PDF", resolution=150)


def pieces_finales() -> list[tuple[str, str, bytes]]:
    """Ce qui manque encore pour un dossier complet (scène 7) : (code de la pièce, nom du fichier, PDF)."""
    return [(code, f"{titre}.pdf", _piece(titre, lignes)) for code, titre, lignes in (
        ("mission", "Ordre de mission", ["Assurance Exemple", "Sinistre DEMO-2026-01", "Mission : évaluer les dommages aux biens mobiliers", "et à l'embellissement du logement."]),
        ("contrat", "Conditions particulières", ["Contrat d'assurance habitation, locataire", "Garanties souscrites : incendie, dégâts des eaux, vol", "Plafond mobilier : 12 000,00 €", "Franchise : 150,00 €"]),
        ("devis", "Devis de remise en état", [f"Établi le {INCENDIE + dt.timedelta(days=4):%d/%m/%Y}", "Peintures Exemple", "Nettoyage des suies : 420,00 €", "Peinture murs et plafond : 980,00 €", "Total TTC : 1 400,00 €"]),
        ("bail", "Contrat de location", ["Bailleur : Agence Exemple", "Locataire : Inès M.", "Studio meublé de 18 m2", "Loyer mensuel : 395,00 €"]),
        ("pompiers", "Attestation d'intervention", ["Sapeurs-pompiers - SDIS Exemple", f"Intervention du {INCENDIE:%d/%m/%Y} à 18 h 40", "Feu limité à un coin de la pièce principale.", "Origine probable : électrique. Aucun blessé."]),
    )]


def pieces_a_deposer(dossier: Path) -> None:
    for nom, titre, lignes in (
        ("Déclaration de sinistre.pdf", "Déclaration de sinistre",
         ["Assurée : Inès M.", f"Date de l'incendie : {INCENDIE:%d/%m/%Y}", "Logement : studio, 86000 Poitiers", "Départ de feu électrique près du bureau."]),
        ("RIB.pdf", "Relevé d'identité bancaire", ["Titulaire : Inès M.", "Banque Exemple", "IBAN : FR00 0000 0000 0000 0000 0000 000"]),
        ("Contrat d'habitation.pdf", "Assurance habitation : conditions particulières",
         ["Assureur : Assurance Exemple", "Contrat n° : HAB-2025-00417", "Souscripteur : Mme Léa Martin",
          "Adresse du logement assuré : 12 rue des Lilas, 86000 Poitiers", "Qualité de l'assuré : locataire",
          "Garanties souscrites : incendie, dégât des eaux, vol", "Franchise : 150 EUR"]),
    ):
        if not (dossier / nom).exists():
            (dossier / nom).write_bytes(_piece(titre, lignes))
    for nom, fabriquer in (("Photo du bureau brûlé.jpg", photo), ("Photo carte d'identité.jpg", photo_carte), ("Scan banque.pdf", scan_releve),
                           ("Bureau avant l'incendie.jpg", photo_avant)):
        if not (dossier / nom).exists():
            fabriquer(dossier / nom)
