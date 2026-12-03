"""
Vérifie origine_ia.py : marques d'IA reconnues, et pas d'alerte sur les pièces ordinaires.

  python jeu_de_test/tester_origine.py

Les fichiers sont fabriqués ici, dans un dossier temporaire, en suivant les normes C2PA et IPTC : aucun ne vient d'une
vraie IA. Ce test montre que le code lit ce qu'il doit lire, pas qu'il reconnaît toutes les images d'IA.
"""
from __future__ import annotations

import io
import struct
import sys
import tempfile
import zlib
from pathlib import Path

from PIL import Image, ImageDraw
from fpdf import FPDF

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent))
import ia_documents  # noqa: E402
import origine_ia  # noqa: E402

MARQUEE = "Bureau avant l'incendie.jpg"  # pièce de la démo, avec une étiquette fabriquée par donnees_fictives.py
IPTC = "http://cv.iptc.org/newscodes/digitalsourcetype/"


# --- fabrication des étiquettes -----------------------------------------------------------------
def c2pa(source: str, outil: str) -> bytes:
    """Étiquette C2PA réduite à l'essentiel : le champ qui suit l'origine commence par une lettre, comme dans les vraies."""
    texte = lambda s: (bytes([0x60 + len(s)]) if len(s) < 24 else b"\x78" + bytes([len(s)])) + s.encode()  # noqa: E731
    corps = b"\xa1" + texte("actions") + b"\x81\xa3" + texte("action") + texte("c2pa.created") + texte("digitalSourceType") + texte(IPTC + source) \
        + texte("parameters") + b"\xa1" + texte("name") + texte(outil)
    boite = lambda genre, contenu: struct.pack(">I", len(contenu) + 8) + genre + contenu  # noqa: E731
    description = boite(b"jumd", b"c2pa\x00\x11\x00\x10\x80\x00\x00\xaa\x00\x38\x9b\x71\x03c2pa\x00")
    return boite(b"jumb", description + boite(b"cbor", corps))


def dans_png(png: bytes, genre: bytes, contenu: bytes) -> bytes:
    bloc = struct.pack(">I", len(contenu)) + genre + contenu + struct.pack(">I", zlib.crc32(genre + contenu))
    return png[:33] + bloc + png[33:]  # juste après l'en-tête


def dans_jpeg(jpeg: bytes, marque: int, contenu: bytes) -> bytes:
    return jpeg[:2] + bytes([0xFF, marque]) + struct.pack(">H", len(contenu) + 2) + contenu + jpeg[2:]


def c2pa_jpeg(jpeg: bytes, etiquette: bytes, coupe: int) -> bytes:
    """Étiquette coupée en deux blocs APP11, l'en-tête de la boîte étant répété."""
    blocs = [etiquette[:coupe], etiquette[:8] + etiquette[coupe:]]
    for n in (2, 1):
        jpeg = dans_jpeg(jpeg, 0xEB, b"JP" + struct.pack(">HI", 1, n) + blocs[n - 1])
    return jpeg


def xmp(attributs: str) -> bytes:
    return (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description {attributs}/></rdf:RDF></x:xmpmeta>').encode()


def photo(taille=(1400, 1000)) -> Image.Image:
    """Image ordinaire : dégradé (sombre en bas, une étoile blanche ne se voit pas sur du blanc) et formes."""
    image = Image.linear_gradient("L").rotate(180).resize(taille).convert("RGB")
    d = ImageDraw.Draw(image)
    for i in range(12):
        d.rectangle((i * 110, 200 + i * 40, i * 110 + 90, 900), fill=(40 + i * 15, 90, 160 - i * 8))
    return image


def octets(image: Image.Image, forme: str, **k) -> bytes:
    t = io.BytesIO()
    image.save(t, forme, **k)
    return t.getvalue()


def poser_etoile(image: Image.Image, taille: int, marge: int, force: float = 0.5) -> Image.Image:
    """Étoile blanche à demi transparente, comme celle de Gemini (forme approchée)."""
    g, k = Image.new("L", (taille * 4, taille * 4)), taille * 2
    pts = []
    for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        arc = [(k + sx * k * (1 - t / 30) ** 2.0, k + sy * k * (t / 30) ** 2.0) for t in range(31)]
        pts += arc if sx * sy > 0 else arc[::-1]
    ImageDraw.Draw(g).polygon(pts, fill=int(255 * force))
    image = image.convert("RGB")
    image.paste((255, 255, 255), (image.width - marge - taille, image.height - marge - taille), g.resize((taille, taille)))
    return image


def pdf(texte: str = "", image: bytes | None = None, outil: str = "") -> bytes:
    p = FPDF()
    if outil:
        p.set_creator(outil)
    p.add_page()
    p.set_font("Helvetica", size=12)
    p.multi_cell(0, 8, texte or "Facture n. 2026-114. Lave-linge 549,99 EUR. Total TTC 549,99 EUR. Merci de votre achat.")
    if image:
        p.image(io.BytesIO(image), w=120)
    return bytes(p.output())


def cas() -> list[tuple[str, bytes, str, str]]:
    """(nom du fichier, contenu, niveau attendu, outil attendu)"""
    jpeg, png = octets(photo(), "JPEG", quality=88), octets(photo(), "PNG")
    chatgpt = dans_png(png, b"caBX", c2pa("trainedAlgorithmicMedia", "ChatGPT"))
    exif = Image.Exif()
    exif[0x0131] = "Midjourney v7"
    telephone = Image.Exif()
    telephone[0x0131], telephone[0x010F] = "Android 16", "Google"
    entete = b"http://ns.adobe.com/xap/1.0/\0"
    capture = Image.open(io.BytesIO(chatgpt)).convert("RGB")
    return [
        # marques à signaler
        ("chatgpt.png", chatgpt, "genere", "ChatGPT (OpenAI)"),
        ("gemini coupee en deux.jpg", c2pa_jpeg(jpeg, c2pa("trainedAlgorithmicMedia", "Google C2PA Core Generator"), 150), "genere", "Google (Gemini)"),
        ("photo retouchee.jpg", c2pa_jpeg(jpeg, c2pa("compositeWithTrainedAlgorithmicMedia", "Samsung Galaxy"), 120), "modifie", "Samsung"),
        ("iptc.jpg", dans_jpeg(jpeg, 0xE1, entete + xmp(f'Iptc4xmpExt:DigitalSourceType="{IPTC}trainedAlgorithmicMedia"')), "genere", ""),
        ("credit google.jpg", dans_jpeg(jpeg, 0xE1, entete + xmp('photoshop:Credit="Made with Google AI"')), "genere", ""),
        ("retouche google.jpg", dans_jpeg(jpeg, 0xE1, entete + xmp('photoshop:Credit="Edited with Google AI"')), "modifie", ""),
        ("aigc.png", dans_png(png, b"iTXt", b"XML:com.adobe.xmp\0\0\0\0\0" + xmp('TC260:AIGC="{&quot;Label&quot;:&quot;1&quot;}"')), "genere", ""),
        ("stable diffusion.png", dans_png(png, b"tEXt", b"parameters\0burnt sofa\nSteps: 30, Sampler: Euler a, CFG scale: 7"), "genere", "Stable Diffusion ou ComfyUI"),
        ("midjourney.jpg", octets(photo(), "JPEG", exif=exif), "genere", ""),
        ("etoile 1024.png", octets(poser_etoile(photo((1024, 1024)), 48, 32), "PNG"), "possible", "Google (Gemini)"),
        ("etoile 2048.jpg", octets(poser_etoile(photo((2048, 1536)), 96, 64), "JPEG", quality=80), "possible", "Google (Gemini)"),
        ("etoile reduite.jpg", octets(poser_etoile(photo((2048, 2048)), 96, 64).resize((1200, 1200)), "JPEG", quality=75), "possible", "Google (Gemini)"),
        ("facture chatgpt.pdf", pdf(outil="ChatGPT"), "genere", ""),
        ("facture avec image.pdf", pdf(image=c2pa_jpeg(jpeg, c2pa("trainedAlgorithmicMedia", "OpenAI"), 150)), "genere", "ChatGPT (OpenAI)"),
        ("mention.pdf", pdf("Attestation de propriété. Document généré par une IA, à relire avant signature."), "possible", ""),
        ("reste de chatgpt.pdf", pdf("Attestation. En tant que modèle de langage, je ne peux pas certifier ce document."), "possible", ""),
        # pièces ordinaires : aucune alerte
        ("photo.jpg", jpeg, "aucune", ""),
        ("photo telephone.jpg", octets(photo(), "JPEG", exif=telephone), "aucune", ""),
        ("photo pixel certifiee.jpg", c2pa_jpeg(jpeg, c2pa("computationalCapture", "Google Pixel Camera"), 120), "aucune", ""),
        ("facture.pdf", pdf(), "aucune", ""),
        ("abonnement chatgpt.pdf", pdf("Facture OpenAI. Abonnement ChatGPT Plus, 23,00 EUR TTC. Formation Gemini et IA : 0 EUR."), "aucune", ""),
        ("facture automatique.pdf", pdf("Facture générée par ordinateur, valable sans signature. Généré par Iadexpert Compta."), "aucune", ""),
        ("abime.png", png[:60], "aucune", ""),
        # limites connues : la capture d'écran n'a plus d'étiquette, l'étoile blanche est invisible sur du papier blanc
        ("etoile sur fond blanc.png", octets(poser_etoile(Image.new("RGB", (1024, 1024), "white"), 48, 32), "PNG"), "aucune", ""),
        ("capture ecran de chatgpt.png", octets(capture, "PNG"), "aucune", ""),
    ]


def main() -> int:
    erreurs = 0
    with tempfile.TemporaryDirectory() as dossier:
        for nom, contenu, niveau, outil in cas():
            f = Path(dossier) / nom
            f.write_bytes(contenu)
            texte = ia_documents.lire_texte(f)[0] if f.suffix == ".pdf" else ""
            r = origine_ia.examiner(f, texte)
            ok = r["niveau"] == niveau and r.get("outil", "") == outil
            erreurs += not ok
            print(f"{'ok    ' if ok else 'ERREUR'} {nom:32} {r['niveau']:9} {r.get('outil', '')}{'' if ok else f'   attendu : {niveau} {outil} | {r}'}")
    ordinaires = sorted((ICI / "documents").iterdir()) + sorted((ICI.parent / "Démo vidéo" / "À déposer").iterdir())
    for f in ordinaires:
        r = origine_ia.examiner(f, ia_documents.lire_texte(f)[0])
        if r["niveau"] != ("genere" if f.name == MARQUEE else "aucune"):
            erreurs += 1
            print(f"ERREUR {f.name} : {r}")
    print(f"{len(ordinaires)} documents du jeu de test et de la démo examinés : seul « {MARQUEE} » doit porter une marque.")
    print("Tout est bon." if not erreurs else f"{erreurs} erreur(s).")
    return erreurs


if __name__ == "__main__":
    sys.exit(main())
