"""
Fabrique le jeu de test de la brique d'IA : 10 documents fictifs, sous forme de
photos ou de PDF scannés (images sans texte), comme ceux qu'enverrait un sinistré.

Toutes les personnes, adresses, numéros et montants sont inventés.
Les bonnes réponses sont dans attendus.csv.

  python jeu_de_test/generer.py
"""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ICI = Path(__file__).parent
DOCS = ICI / "documents"
POLICE = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
POLICE_GRAS = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
POLICE_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
random.seed(7)


def police(taille, gras=False, mono=False):
    for chemin in ([POLICE_MONO] if mono else [POLICE_GRAS if gras else POLICE]) + ["arial.ttf"]:
        try:
            return ImageFont.truetype(chemin, taille)
        except OSError:
            continue
    return ImageFont.load_default()


def page(lignes, largeur=1240, hauteur=1754, marge=90, interligne=1.45):
    """lignes : liste de (texte, taille, gras) ou (texte, taille, gras, mono)."""
    im = Image.new("RGB", (largeur, hauteur), "white")
    d = ImageDraw.Draw(im)
    y = marge
    for l in lignes:
        texte, taille, gras = l[:3]
        mono = len(l) > 3 and l[3]
        if texte:
            d.text((marge, y), texte, fill=(25, 25, 25), font=police(taille, gras, mono))
        y += int(taille * interligne)
    d.text((marge, hauteur - 70), "DOCUMENT FICTIF – jeu de test Fényx", fill=(150, 150, 150), font=police(18))
    return im


def effet_photo(im, angle=2.5, flou=1.0, ombre=True):
    """Simule une photo de téléphone : légère rotation, flou, éclairage inégal, fond de table."""
    im = im.rotate(angle, expand=True, fillcolor=(120, 100, 80))
    if ombre:
        voile = Image.new("L", im.size, 0)
        dv = ImageDraw.Draw(voile)
        for i in range(0, im.width, 8):
            dv.line([(i, 0), (i, im.height)], fill=int(60 * i / im.width))
        im = Image.composite(Image.new("RGB", im.size, (60, 60, 60)), im, voile.point(lambda v: v // 2))
    im = im.filter(ImageFilter.GaussianBlur(flou))
    pixels = im.load()
    for _ in range(im.width * im.height // 60):
        x, y = random.randrange(im.width), random.randrange(im.height)
        r, g, b = pixels[x, y]
        bruit = random.randint(-25, 25)
        pixels[x, y] = (max(0, min(255, r + bruit)), max(0, min(255, g + bruit)), max(0, min(255, b + bruit)))
    return im


def scan_pdf(im, chemin):
    """Enregistre une image en PDF sans couche de texte, comme un scanner."""
    im.convert("L").filter(ImageFilter.GaussianBlur(0.4)).save(chemin, "PDF", resolution=150)


def main():
    DOCS.mkdir(parents=True, exist_ok=True)

    # 1. Facture d'un téléviseur, photographiée sur une table
    facture = page([
        ("ÉLECTRO CENTRE POITIERS", 40, True), ("12 avenue du Futuroscope, 86360 Chasseneuil", 22, False), ("", 22, False),
        ("FACTURE N° FA-2023-04417", 32, True), ("Date : 14/03/2023", 24, False), ("Client : M. Hugo Lemaire", 24, False),
        ("", 22, False), ("Désignation                         Qté      Prix unitaire", 22, True),
        ("Téléviseur LED 55 pouces 4K          1          649,00 €", 22, False),
        ("Support mural orientable             1           39,90 €", 22, False), ("", 22, False),
        ("Total HT : 574,08 €", 24, False), ("TVA 20 % : 114,82 €", 24, False), ("Total TTC : 688,90 €", 28, True),
        ("", 22, False), ("Réglé par carte bancaire. Merci de votre achat !", 22, False)])
    effet_photo(facture, angle=3.5, flou=1.1).save(DOCS / "01 facture televiseur.jpg", quality=80)

    # 2. Ticket de caisse étroit
    ticket = page([
        ("BRICO MARCHÉ", 34, True), ("Poitiers Sud", 22, False), ("", 20, False), ("TICKET CLIENT", 26, True),
        ("02/09/2025  17:42  Caisse 4", 20, False), ("", 20, False), ("PERCEUSE VISSEUSE 18V      89,90", 20, False, True),
        ("LOT 2 BATTERIES             34,50", 20, False, True), ("", 20, False), ("TOTAL           124,40 EUR", 24, True, True),
        ("CB SANS CONTACT             124,40", 20, False, True), ("", 20, False), ("Conservez ce ticket", 20, False)],
        largeur=620, hauteur=1100, marge=50)
    effet_photo(ticket, angle=-2, flou=0.8, ombre=False).save(DOCS / "02 ticket bricolage.jpg", quality=80)

    # 3. RIB scanné
    rib = page([
        ("Banque Régionale de l'Ouest", 34, True), ("", 22, False), ("RELEVÉ D'IDENTITÉ BANCAIRE", 30, True), ("", 22, False),
        ("Titulaire du compte : Mme Claire FONTAINE", 24, False), ("Domiciliation : Agence Poitiers Centre", 24, False), ("", 22, False),
        ("Code banque   Code guichet   N° de compte     Clé RIB", 22, True), ("30004         00415          00012345678      52", 22, False, True),
        ("", 22, False), ("IBAN : FR76 3000 4004 1500 0123 4567 852", 24, False, True), ("BIC : BROUFRPPXXX", 24, False, True)])
    scan_pdf(rib, DOCS / "03 rib.pdf")

    # 4. Carte d'identité (spécimen inventé), photographiée
    carte = Image.new("RGB", (1000, 640), (225, 232, 240))
    d = ImageDraw.Draw(carte)
    d.text((40, 30), "RÉPUBLIQUE FRANÇAISE", fill=(20, 40, 90), font=police(30, True))
    d.text((40, 75), "CARTE NATIONALE D'IDENTITÉ", fill=(20, 40, 90), font=police(28, True))
    d.rectangle((40, 140, 290, 460), fill=(190, 195, 205))
    d.text((90, 280), "PHOTO", fill=(120, 120, 130), font=police(30))
    for i, (k, v) in enumerate([("Nom", "SPECIMEN"), ("Prénoms", "Lucie Anne"), ("Sexe", "F"),
                                ("Date de naissance", "04 05 1988"), ("Lieu de naissance", "POITIERS (86)")]):
        d.text((330, 145 + i * 62), k, fill=(90, 90, 110), font=police(18))
        d.text((330, 168 + i * 62), v, fill=(10, 10, 10), font=police(26, True))
    d.text((40, 520), "IDFRASPECIMEN<<<<<<<<<<<<<<<<<<<<<<<<<<", fill=(10, 10, 10), font=police(26, mono=True))
    d.text((40, 565), "8805046F3301178LUCIE<<ANNE<<<<<<<<<<<<<", fill=(10, 10, 10), font=police(26, mono=True))
    fond = Image.new("RGB", (1300, 950), (110, 90, 70))
    fond.paste(carte, (150, 150))
    effet_photo(fond, angle=-4, flou=0.9).save(DOCS / "04 carte identite.jpg", quality=80)

    # 5. Attestation de prêt (mainlevée demandée par l'assuré), scannée
    pret = page([
        ("Crédit Mutuel du Centre-Ouest", 32, True), ("Service crédits aux particuliers", 22, False), ("", 22, False),
        ("ATTESTATION DE PRÊT IMMOBILIER", 30, True), ("", 22, False),
        ("Nous attestons que M. et Mme ROUSSEL, emprunteurs,", 24, False),
        ("sont titulaires d'un prêt immobilier n° 0087-554-21", 24, False),
        ("finançant le bien situé 8 rue des Écoles, 33680 Le Porge.", 24, False), ("", 22, False),
        ("Montant emprunté : 185 000,00 €", 24, False), ("Capital restant dû au 30/09/2026 : 142 318,55 €", 24, False),
        ("Mensualité : 912,40 €   TAEG : 1,92 %", 24, False), ("", 22, False),
        ("Fait à Bordeaux, le 6 octobre 2026", 24, False), ("Le conseiller", 24, False)])
    scan_pdf(pret, DOCS / "05 attestation pret.pdf")

    # 6. Attestation de propriété d'un notaire, scannée
    notaire = page([
        ("Office notarial de Maître Bernard DUVAL", 30, True), ("Notaire à Lacanau (33680)", 22, False), ("", 22, False),
        ("ATTESTATION DE PROPRIÉTÉ", 32, True), ("", 22, False),
        ("Je soussigné, Maître Bernard DUVAL, notaire, certifie que", 24, False),
        ("Monsieur Karim BELAÏD est propriétaire de la maison", 24, False),
        ("située 3 route de Saumos, 33680 Le Porge,", 24, False),
        ("cadastrée section AB n° 214, suivant acte de vente", 24, False),
        ("reçu en l'étude le 12 juin 2015.", 24, False), ("", 22, False),
        ("Fait pour servir et valoir ce que de droit.", 24, False), ("Le 21 octobre 2026", 24, False)])
    scan_pdf(notaire, DOCS / "06 attestation propriete.pdf")

    # 7. Devis d'un peintre, photographié
    devis = page([
        ("SARL Peintures Moreau", 34, True), ("Peinture, revêtements de sols", 22, False), ("", 22, False),
        ("DEVIS N° 2026-118", 32, True), ("Établi le 15/10/2026 – Validité de l'offre : 30 jours", 22, False),
        ("Chantier : 27 rue du Lac, 33680 Le Porge", 22, False), ("", 22, False),
        ("Lessivage et traitement anti-suie des murs        1 450,00 €", 22, False),
        ("Fourniture et pose peinture (85 m²)                3 120,00 €", 22, False),
        ("Main d'oeuvre et protection du chantier             680,00 €", 22, False), ("", 22, False),
        ("Total HT : 5 250,00 €   TVA 10 % : 525,00 €", 24, False), ("Total TTC : 5 775,00 €", 28, True),
        ("", 22, False), ("Bon pour accord, date et signature :", 22, False)])
    effet_photo(devis, angle=1.5, flou=1.3).save(DOCS / "07 devis peintre.jpg", quality=75)

    # 8. Attestation des pompiers
    sdis = page([
        ("Service départemental d'incendie et de secours de la Gironde", 26, True), ("Centre de secours de Lacanau", 22, False),
        ("", 22, False), ("ATTESTATION D'INTERVENTION", 32, True), ("", 22, False),
        ("Les sapeurs-pompiers sont intervenus le 23/07/2026 à 15 h 10", 24, False),
        ("pour un feu d'habitation au 12 allée des Pins, 33680 Le Porge.", 24, False),
        ("Demandeur : Mme Inès MARTIN", 24, False), ("", 22, False),
        ("Le présent document est délivré à la demande de l'intéressée.", 24, False), ("Le chef de centre", 24, False)])
    sdis.convert("L").save(DOCS / "08 attestation pompiers.png")

    # 9. Relevé de compte, scanné (cas proche du RIB : même banque)
    releve = page([
        ("Banque Régionale de l'Ouest", 32, True), ("RELEVÉ DE COMPTE N° 9", 28, True), ("Du 01/09/2026 au 30/09/2026", 22, False),
        ("Compte courant de Mme Claire FONTAINE", 22, False), ("", 22, False),
        ("Date      Libellé de l'opération              Débit      Crédit", 22, True, True),
        ("02/09     CB FNAC POITIERS                   329,99", 20, False, True),
        ("05/09     VIR SALAIRE                                   2 140,00", 20, False, True),
        ("12/09     CB IKEA BORDEAUX                   458,00", 20, False, True),
        ("20/09     PRLV EDF                            74,30", 20, False, True), ("", 22, False),
        ("Ancien solde : 1 204,15 €    Nouveau solde : 2 481,86 €", 22, True)])
    scan_pdf(releve, DOCS / "09 releve de compte.pdf")

    # 10. Photo des dégâts : reprise de la démo (aucun texte)
    photo = Image.open(ICI.parent / "Démo vidéo" / "À déposer" / "Photo du bureau brûlé.jpg")
    photo.save(DOCS / "10 photo degats.jpg", quality=85)

    print(f"10 documents écrits dans {DOCS}")


if __name__ == "__main__":
    main()
