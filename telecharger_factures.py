#!/usr/bin/env python3
"""
Télécharge les factures PDF reçues sur Gmail au cours des 12 derniers mois
et les range par catégorie dans le dossier « Factures » du Bureau :

  Bureau\\Factures\\
      Mes factures.html          <- tableau de bord (double-clic)
      Énergie & Eau\\...
      Télécom & Internet\\...
      ...

Seuls les PDF reconnus comme des factures sont gardés : devis, CGV, contrats,
bons de commande, attestations, billets, etc. sont écartés.
Les catégories se règlent dans categories.py.

Prérequis (une seule fois) :
  1. Validation en 2 étapes activée sur le compte Google
  2. Créer un « mot de passe d'application » : https://myaccount.google.com/apppasswords
  3. python -m pip install pypdf pypdfium2 pillow

L'adresse Gmail est demandée à la première utilisation, puis retenue sur l'ordinateur
(voir compte.py). Pour en changer : « Changer de compte », dans la page.

Usage :
  python telecharger_factures.py               # 365 derniers jours, puis tableau de bord
  python telecharger_factures.py --essai       # n'écrit rien, montre ce qui serait gardé
  python telecharger_factures.py --jours 90    # autre période
  python telecharger_factures.py --depuis 2025-01-01 --jusqu-au 2025-06-30
  python telecharger_factures.py --tout        # analyse TOUS les PDF reçus (plus lent)
  python telecharger_factures.py --rescanner   # réanalyse aussi les e-mails déjà traités
  python telecharger_factures.py --ouvrir      # ouvre seulement le tableau de bord (envoi, Explorateur,
                                               # choix de la période et synchronisation)
  python telecharger_factures.py --index       # régénère seulement « Mes factures.html »

Le mot de passe d'application est demandé au lancement (il n'est jamais
enregistré). On peut aussi le fournir via la variable d'environnement
GMAIL_MOT_DE_PASSE_APP.

Le script peut être relancé sans risque. Il retient dans un fichier caché
(.cache_factures.json, à la racine du dossier Factures) les e-mails déjà traités
— factures téléchargées comme PDF écartés — et ne les télécharge plus.
Les factures déjà présentes ne sont jamais dupliquées (comparaison du contenu).
Supprimer le dossier Factures repart de zéro.
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import email
import email.policy
import getpass
import hashlib
import imaplib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from io import BytesIO
from pathlib import Path

try:
    from pypdf import PdfReader
except ImportError:
    sys.exit("Il manque la bibliothèque pypdf. Installe-la avec :\n  python -m pip install pypdf pypdfium2 pillow")

from collections import Counter, defaultdict

from categories import AUTRES, RENOMMAGES, categoriser
from compte import Compte, nettoyer_adresse
from tableau_de_bord import FICHIER_CACHE, NOM_HTML, TableauDeBord, ecrire_fichier_cache, ecrire_html

logging.getLogger("pypdf").setLevel(logging.CRITICAL)

NOM_DOSSIER = "Factures"
IMAP_HOTE = "imap.gmail.com"

# Pré-filtre côté Gmail (volontairement large) : le vrai tri se fait ensuite
# sur le nom et le contenu de chaque PDF.
MOTS_RECHERCHE = [
    "facture", "factures", "facturation", "invoice", "invoices", "receipt", "reçu",
    "billing", "\"note d'honoraires\"", "abonnement", "subscription", "paiement", "payment",
    "\"ticket de caisse\"", "ticket", "commande", "order", "achat", "purchase",
]

# À augmenter quand les règles de tri changent : les e-mails dont aucun PDF n'avait été
# gardé seront alors réexaminés automatiquement à la prochaine recherche.
VERSION_REGLES = 2

# ---------------------------------------------------------------------------
# Règles de tri (appliquées sur du texte en minuscules, sans accents)
# ---------------------------------------------------------------------------
_PAS_LETTRE_AVANT = r"(?<![a-z])"
_PAS_LETTRE_APRES = r"(?![a-z])"

# Nom de fichier
RE_NOM_NEG_FORT = re.compile(r"(devis|quote|quotation|pro.?forma|bon.?de.?commande|purchase.?order)")
RE_NOM_FACTURE = re.compile(r"(factur|invoice|rechnung|honoraires)")
RE_NOM_NEG = re.compile(
    r"(cgv|cgu|conditions|terms|contrat|contract|brochure|catalog|newsletter|mandat"
    rf"|{_PAS_LETTRE_AVANT}rib{_PAS_LETTRE_APRES}|{_PAS_LETTRE_AVANT}cv{_PAS_LETTRE_APRES}"
    r"|echeancier|attestation|notice|guide|billet|ticket|boarding|bulletin|releve|flyer|presentation)"
)
RE_NOM_RECU = re.compile(rf"(receipt|{_PAS_LETTRE_AVANT}recu{_PAS_LETTRE_APRES})")
# Ticket de caisse : preuve d'achat valable pour l'assurance (le ticket de carte bancaire, lui, est écarté)
RE_TICKET_CAISSE = re.compile(r"ticket.?(de.?)?caisse|ticketcaisse|kassenbon")

# Contenu du PDF
RE_NUMERO_FACTURE = re.compile(
    r"(numero de (la )?facture"
    r"|\bn ?[°o]\.? ?(de )?(la )?facture"
    r"|\bfacture ?(n ?[°o]|num(ero)?\b|no\b|#|ref)"
    r"|\bref(erence)?\.? (de )?(la )?facture"
    r"|\binvoice ?(number|no\b|n ?[°o]|#|id\b|ref)"
    r"|facture d'acompte|facture rectificative|rechnungsnummer|numero de factura)"
)
RE_MOT_FACTURE = re.compile(r"\b(factures?|invoices?|rechnung|factura|fattura|note d'honoraires)\b")
RE_MONTANT = re.compile(r"(total|montant|amount|\btva\b|\bvat\b|\bttc\b|\bht\b|€|\beur\b|\$|£)")
# Titres qui ne sont jamais ceux d'une facture
RE_TETE_NEG_FORT = re.compile(
    r"(pro ?-?forma|conditions generales|conditions particulieres|terms (and|&) conditions"
    r"|terms of (service|use)|conditions d'utilisation|attestation|mandat de prelevement"
    r"|direct debit mandate)"
)
# Titres de documents qui ne sont pas des factures, mais qu'une facture peut citer
RE_TETE_NEG_FAIBLE = re.compile(
    r"(\bdevis\b|bon de commande|purchase order|quotation|\bquote\b|confirmation de (votre )?commande"
    r"|recapitulatif de (votre )?commande|order confirmation|echeancier|releve de compte"
    r"|bulletin de (paie|salaire))"
)

TAILLE_TETE = 600  # nb de caractères considérés comme « en-tête » de la 1re page


def normaliser(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", texte.replace("’", "'"))
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texte.lower()).strip()


def extraire_texte(donnees: bytes) -> tuple[str, str, int]:
    """Renvoie (texte page 1, texte des 3 premières pages, nombre de pages)."""
    try:
        lecteur = PdfReader(BytesIO(donnees), strict=False)
        if lecteur.is_encrypted and not lecteur.decrypt(""):
            return "", "", 0
        nb_pages = len(lecteur.pages)
        textes = []
        for page in lecteur.pages[:3]:
            try:
                textes.append(page.extract_text() or "")
            except Exception:
                textes.append("")
        return normaliser(textes[0] if textes else ""), normaliser(" ".join(textes)), nb_pages
    except Exception:
        return "", "", 0


def est_une_facture(nom_fichier: str, page1: str, texte: str, nb_pages: int) -> tuple[bool, str]:
    nom = normaliser(nom_fichier)
    if RE_NOM_NEG_FORT.search(nom):
        return False, "nom de fichier : devis / proforma / commande"
    if RE_NOM_FACTURE.search(nom):
        return True, "nom de fichier"
    if RE_TICKET_CAISSE.search(nom):
        return True, "ticket de caisse (preuve d'achat)"
    if RE_NOM_NEG.search(nom):
        return False, "nom de fichier : CGV, contrat, billet, attestation…"

    if not texte:
        return False, "PDF sans texte lisible (scan ou protégé) et nom non explicite"
    tete = page1[:TAILLE_TETE]
    if RE_TETE_NEG_FORT.search(tete):
        return False, "contenu : proforma, CGV, attestation, mandat…"
    if RE_TICKET_CAISSE.search(tete):
        return True, "contenu : ticket de caisse (preuve d'achat)"
    if RE_NUMERO_FACTURE.search(texte):
        return True, "contenu : numéro de facture"
    if RE_TETE_NEG_FAIBLE.search(tete):
        return False, "contenu : devis, commande, échéancier, relevé…"
    if RE_MOT_FACTURE.search(tete) and RE_MONTANT.search(page1) and nb_pages <= 6:
        return True, "contenu : titre « facture » + montants"
    return False, "aucun indice de facture"


# ---------------------------------------------------------------------------
# Lecture des e-mails
# ---------------------------------------------------------------------------
@dataclass
class PieceJointe:
    nom: str
    donnees: bytes
    garder: bool
    raison: str
    texte: str = ""


def decoder_entete(valeur: str | None) -> str:
    if not valeur:
        return ""
    try:
        return reparer(str(make_header(decode_header(valeur))))
    except Exception:
        return reparer(str(valeur))


def analyser_message(msg: Message) -> list[PieceJointe]:
    pieces = []
    for partie in msg.walk():
        if partie.is_multipart():
            continue
        try:
            nom = decoder_entete(partie.get_filename())
            type_mime = partie.get_content_type()
        except Exception:  # en-tête de pièce jointe malformé
            continue
        if not (nom.lower().endswith(".pdf") or type_mime == "application/pdf"):
            continue
        try:
            donnees = partie.get_payload(decode=True)
        except Exception:
            continue
        if not donnees or b"%PDF" not in donnees[:1024]:
            continue
        nom = nom or "document.pdf"
        page1, texte, nb_pages = extraire_texte(donnees)
        garder, raison = est_une_facture(nom, page1, texte, nb_pages)
        pieces.append(PieceJointe(nom, donnees, garder, raison, texte))

    # Si le mail contient une facture ET un reçu (cas Stripe & co), on ne garde que la facture.
    if any(p.garder and RE_NOM_FACTURE.search(normaliser(p.nom)) for p in pieces):
        for p in pieces:
            nom = normaliser(p.nom)
            if p.garder and RE_NOM_RECU.search(nom) and not RE_NOM_FACTURE.search(nom):
                p.garder, p.raison = False, "reçu en double de la facture du même e-mail"
    return pieces


def entete(msg: Message, nom: str) -> str:
    try:
        return str(msg.get(nom) or "")
    except Exception:  # en-tête malformé
        return ""


def expediteur_court(msg: Message) -> str:
    nom, adresse = parseaddr(decoder_entete(entete(msg, "From")))
    if not nom:
        domaine = adresse.split("@")[-1] if "@" in adresse else adresse
        parties = domaine.split(".")
        nom = parties[-2] if len(parties) >= 2 else domaine
    return nettoyer(nom, 40) or "inconnu"


def date_message(msg: Message) -> dt.datetime:
    try:
        return parsedate_to_datetime(entete(msg, "Date"))
    except Exception:
        return dt.datetime.now()


def reparer(texte: str) -> str:
    """Répare les accents d'un en-tête envoyé en UTF-8 brut (ex. « Billet_Ã©lectronique »)."""
    try:
        octets = texte.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return texte
    try:
        return octets.decode("utf-8")
    except UnicodeDecodeError:
        return octets.decode("latin-1")


def nettoyer(texte: str, longueur_max: int) -> str:
    texte = re.sub(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff]', " ", texte)
    texte = re.sub(r"\s+", " ", texte).strip(" .")
    return texte[:longueur_max].strip(" .")


def sans_extension(nom: str) -> str:
    return re.sub(r"(\.pdf)+$", "", nom, flags=re.IGNORECASE)


def cle_doublon(expediteur: str, nom: str) -> tuple[str, str] | None:
    """Même expéditeur + même nom de PDF portant un numéro (≥ 6 chiffres) = même facture renvoyée."""
    base = nettoyer(sans_extension(nom), 80).lower()
    if len(re.findall(r"\d", base)) < 6:
        return None
    return expediteur.lower(), base


@dataclass
class Facture:
    date: dt.datetime
    expediteur: str
    cle_expediteur: str
    nom_final: str
    categorie: str
    donnees: bytes
    msgid: str | None = None


# ---------------------------------------------------------------------------
# Programme principal
# ---------------------------------------------------------------------------
def dossier_bureau() -> Path:
    if os.name == "nt":
        tampon = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x10 (suit aussi une redirection OneDrive)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, tampon) == 0 and tampon.value:
            return Path(tampon.value)
    return Path.home() / "Desktop"


def boite_tous_les_messages(imap: imaplib.IMAP4_SSL) -> str:
    """Trouve « Tous les messages » quelle que soit la langue de Gmail (drapeau \\All)."""
    _, boites = imap.list()
    for ligne in boites or []:
        ligne = ligne.decode(errors="replace") if isinstance(ligne, bytes) else str(ligne)
        if "\\All" in ligne:
            m = re.search(r'"([^"]+)"\s*$', ligne)
            if m:
                return m.group(1)
    return "INBOX"


def chemin_libre(dossier: Path, nom: str) -> Path:
    chemin = dossier / nom
    n = 2
    while chemin.exists():
        chemin = dossier / f"{Path(nom).stem}_{n}.pdf"
        n += 1
    return chemin


def migrer_rubriques(dossier: Path) -> None:
    """Renomme les dossiers des anciennes versions (« Shopping » -> « Achats d'objets »…)."""
    for ancien, nouveau in RENOMMAGES.items():
        source, cible = dossier / ancien, dossier / nouveau
        if not source.is_dir():
            continue
        if not cible.exists():
            source.rename(cible)
            continue
        for f in list(source.iterdir()):
            f.rename(chemin_libre(cible, f.name) if f.is_file() else cible / f.name)
        try:
            source.rmdir()
        except OSError:
            pass


def ranger_racine(dossier: Path) -> int:
    """Range par catégorie les PDF restés à la racine (téléchargés par l'ancienne version)."""
    migrer_rubriques(dossier)
    deplaces = 0
    for f in sorted(dossier.glob("*.pdf")):
        parties = f.stem.split("_", 2)
        expediteur = parties[1] if len(parties) == 3 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", parties[0]) else ""
        _, texte, _ = extraire_texte(f.read_bytes())
        sous_dossier = dossier / categoriser(expediteur, "", f.name, texte)
        sous_dossier.mkdir(exist_ok=True)
        f.rename(chemin_libre(sous_dossier, f.name))
        deplaces += 1
    return deplaces


# ---------------------------------------------------------------------------
# Mémoire des e-mails déjà traités (fichier caché à la racine du dossier Factures)
# ---------------------------------------------------------------------------
class ErreurConnexion(PermissionError):
    """Gmail a refusé le mot de passe d'application."""


@dataclass
class Bilan:
    trouves: int = 0        # e-mails avec PDF renvoyés par la recherche Gmail
    deja_traites: int = 0   # ignorés car déjà téléchargés ou déjà écartés
    a_analyser: int = 0
    analyses: int = 0
    nouvelles: int = 0
    doublons: int = 0
    ecartes: int = 0
    annule: bool = False
    par_categorie: dict = field(default_factory=dict)


def lire_cache(dossier: Path, adresse: str) -> dict:
    try:
        cache = json.loads((dossier / FICHIER_CACHE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    if not isinstance(cache, dict) or cache.get("adresse") != adresse.lower():
        cache = {"adresse": adresse.lower()}
    cache.setdefault("messages", {})
    return cache


def ecrire_cache(dossier: Path, cache: dict) -> None:
    ecrire_fichier_cache(dossier / FICHIER_CACHE, json.dumps(cache, ensure_ascii=False, separators=(",", ":")))


def identifiants_gmail(imap: imaplib.IMAP4_SSL, uids: list[bytes]) -> dict[bytes, str]:
    """UID -> identifiant Gmail permanent (X-GM-MSGID), récupérés par lots, sans télécharger les e-mails."""
    resultat: dict[bytes, str] = {}
    for i in range(0, len(uids), 300):
        lot = b",".join(uids[i:i + 300]).decode()
        try:
            statut, reponse = imap.uid("FETCH", lot, "(X-GM-MSGID)")
        except imaplib.IMAP4.error:
            return resultat
        if statut != "OK":
            continue
        for element in reponse or []:
            ligne = element[0] if isinstance(element, tuple) else element
            if not isinstance(ligne, bytes):
                continue
            uid, msgid = re.search(rb"UID (\d+)", ligne), re.search(rb"X-GM-MSGID (\d+)", ligne)
            if uid and msgid:
                resultat[uid.group(1)] = msgid.group(1).decode()
    return resultat


# ---------------------------------------------------------------------------
# Synchronisation (utilisée par la ligne de commande ET par le tableau de bord)
# ---------------------------------------------------------------------------
def synchroniser(adresse: str, mot_de_passe: str, dossier: Path, depuis: dt.date,
                 jusqu_au: dt.date | None = None, *, tout: bool = False, essai: bool = False,
                 rescanner: bool = False, journal: Callable[[str], None] = print,
                 progres: Callable[[dict], None] | None = None,
                 annuler: threading.Event | None = None) -> Bilan:
    bilan = Bilan()
    signaler = progres or (lambda _: None)
    periode = f"du {depuis:%d/%m/%Y}" + (f" au {jusqu_au:%d/%m/%Y}" if jusqu_au else " à aujourd'hui")

    signaler({"etape": "connexion"})
    journal(f"Connexion à Gmail ({adresse})…")
    imap = imaplib.IMAP4_SSL(IMAP_HOTE, timeout=120)
    factures: list[Facture] = []
    entrees: dict[str, dict] = {}  # identifiant Gmail -> résumé du traitement, pour la mémoire
    try:
        try:
            imap.login(adresse, mot_de_passe.replace(" ", "").strip())
        except imaplib.IMAP4.error:
            raise ErreurConnexion(
                "Connexion refusée. Vérifie que tu utilises bien un MOT DE PASSE D'APPLICATION "
                "(pas ton mot de passe Google) : https://myaccount.google.com/apppasswords"
            ) from None

        boite = boite_tous_les_messages(imap)
        imap.select(f'"{boite}"', readonly=True)

        signaler({"etape": "recherche"})
        requete = f"after:{depuis:%Y/%m/%d} has:attachment filename:pdf"
        if jusqu_au:
            requete += f" before:{jusqu_au + dt.timedelta(days=1):%Y/%m/%d}"
        if not tout:
            requete += " {" + " ".join(MOTS_RECHERCHE) + "}"
        imap.literal = requete.encode("utf-8")
        statut, donnees = imap.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
        if statut != "OK":
            raise RuntimeError(f"La recherche Gmail a échoué : {donnees}")
        uids = donnees[0].split() if donnees and donnees[0] else []

        cache = lire_cache(dossier, adresse)
        msgids = identifiants_gmail(imap, uids) if uids else {}
        # e-mails écartés avec d'anciennes règles de tri : on les réexamine une fois
        a_revoir = set()
        if cache.get("version_regles") != VERSION_REGLES:
            a_revoir = {m for m, e in cache["messages"].items() if not e.get("f")}
        a_traiter = [u for u in uids
                     if rescanner or msgids.get(u) not in cache["messages"] or msgids.get(u) in a_revoir]
        bilan.trouves, bilan.a_analyser = len(uids), len(a_traiter)
        bilan.deja_traites = len(uids) - len(a_traiter)
        signaler({"trouves": bilan.trouves, "deja_traites": bilan.deja_traites, "total": len(a_traiter)})
        journal(f"{len(uids)} e-mail(s) avec PDF {periode} : {bilan.deja_traites} déjà traité(s), "
                f"{len(a_traiter)} à analyser.\n")

        if not essai:
            dossier.mkdir(parents=True, exist_ok=True)
            if n := ranger_racine(dossier):
                journal(f"{n} facture(s) déjà présente(s) rangée(s) par catégorie.\n")
        existants = list(dossier.rglob("*.pdf")) if dossier.exists() else []
        deja_vus = {hashlib.sha256(f.read_bytes()).hexdigest() for f in existants}
        noms_vus = set()
        memoire: dict[str, Counter] = defaultdict(Counter)  # fournisseur -> dossier où sont déjà ses factures
        for f in existants:
            parties = f.stem.split("_", 2)
            if len(parties) == 3 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", parties[0]):
                if cle := cle_doublon(parties[1], parties[2]):
                    noms_vus.add(cle)
                relatif = f.relative_to(dossier).parts
                if len(relatif) >= 2:
                    memoire[parties[1]][relatif[0]] += 1

        noms_perso = set()  # documents que tu t'es envoyés toi-même
        for i, uid in enumerate(a_traiter, 1):
            if annuler is not None and annuler.is_set():
                bilan.annule = True
                journal("\nSynchronisation arrêtée : ce qui a déjà été analysé est conservé.")
                break
            signaler({"etape": "analyse", "fait": i - 1, "total": len(a_traiter), "nouvelles": len(factures),
                      "ecartes": bilan.ecartes, "doublons": bilan.doublons})
            statut, reponse = imap.uid("FETCH", uid, "(BODY.PEEK[])")  # PEEK : ne marque pas comme lu
            brut = next((r[1] for r in reponse or [] if isinstance(r, tuple)), None)
            if statut != "OK" or not brut:
                continue
            msg = email.message_from_bytes(brut, policy=email.policy.default)
            date = date_message(msg)
            expediteur = expediteur_court(msg)
            expediteur_complet = decoder_entete(entete(msg, "From"))
            sujet = decoder_entete(entete(msg, "Subject"))
            if parseaddr(expediteur_complet)[1].lower() == adresse.lower():
                noms_perso.add(expediteur)
            msgid = msgids.get(uid)
            entree = {"d": f"{date:%Y-%m-%d}", "e": expediteur, "f": [], "x": [], "dbl": 0}

            for pj in analyser_message(msg):
                prefixe = f"[{i}/{len(a_traiter)}]"
                if not pj.garder:
                    bilan.ecartes += 1
                    entree["x"].append([pj.nom, pj.raison])
                    journal(f"{prefixe} écarté  {pj.nom}  ({expediteur}) — {pj.raison}")
                    continue
                empreinte = hashlib.sha256(pj.donnees).hexdigest()
                cle = cle_doublon(expediteur, pj.nom)
                if empreinte in deja_vus or (cle and cle in noms_vus):
                    bilan.doublons += 1
                    entree["dbl"] += 1
                    journal(f"{prefixe} doublon {pj.nom}  ({expediteur}) — déjà récupéré")
                    continue
                deja_vus.add(empreinte)
                if cle:
                    noms_vus.add(cle)
                nom_final = f"{date:%Y-%m-%d}_{expediteur}_{nettoyer(sans_extension(pj.nom), 80) or 'facture'}.pdf"
                categorie = categoriser(expediteur_complet, sujet, pj.nom, pj.texte)
                factures.append(Facture(date, expediteur, expediteur_complet.lower(), nom_final, categorie,
                                        pj.donnees, msgid))
                journal(f"{prefixe} FACTURE {nom_final}")
            bilan.analyses += 1
            if msgid:
                entrees[msgid] = entree
    finally:
        try:
            imap.logout()
        except Exception:
            pass

    # Un même fournisseur va toujours dans le même dossier :
    #  1. celui où sont déjà ses factures (y compris si tu en as déplacé une à la main) ;
    #  2. sinon la catégorie majoritaire parmi ses factures de ce téléchargement.
    votes: dict[str, Counter] = defaultdict(Counter)
    for f in factures:
        if f.expediteur not in noms_perso:
            votes[f.cle_expediteur][f.categorie] += 1
    for f in factures:
        if f.expediteur in noms_perso:
            continue
        deja_range = memoire[f.expediteur].most_common(1)[0][0] if f.expediteur in memoire else AUTRES
        if deja_range != AUTRES:
            f.categorie = deja_range
            continue
        v = votes[f.cle_expediteur]
        utiles = Counter({c: n for c, n in v.items() if c != AUTRES}) or v
        f.categorie = utiles.most_common(1)[0][0]

    signaler({"etape": "enregistrement", "fait": bilan.analyses, "total": bilan.a_analyser,
              "nouvelles": len(factures), "ecartes": bilan.ecartes, "doublons": bilan.doublons})
    par_categorie: dict[str, list[Facture]] = defaultdict(list)
    for f in factures:
        par_categorie[f.categorie].append(f)
        if not essai:
            sous_dossier = dossier / f.categorie
            sous_dossier.mkdir(exist_ok=True)
            chemin = chemin_libre(sous_dossier, f.nom_final)
            chemin.write_bytes(f.donnees)
            horodatage = f.date.timestamp()
            os.utime(chemin, (horodatage, horodatage))
            if f.msgid in entrees:
                entrees[f.msgid]["f"].append(chemin.relative_to(dossier).as_posix())

    if not essai:
        cache["messages"].update(entrees)
        if not bilan.annule:
            cache["version_regles"] = VERSION_REGLES
        cache["derniere_synchro"] = {
            "le": dt.datetime.now().isoformat(timespec="seconds"),
            "depuis": depuis.isoformat(), "jusqu_au": jusqu_au.isoformat() if jusqu_au else None,
            "nouvelles": len(factures), "annule": bilan.annule,
        }
        ecrire_cache(dossier, cache)

    bilan.nouvelles = len(factures)
    bilan.par_categorie = {c: sorted(f.nom_final for f in l) for c, l in par_categorie.items()}
    journal("\n" + "-" * 60)
    action = "seraient enregistrées" if essai else "enregistrées"
    journal(f"{len(factures)} nouvelle(s) facture(s) {action} dans : {dossier}\n")
    for categorie, noms in sorted(bilan.par_categorie.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        journal(f"  {categorie} ({len(noms)})")
        for nom in noms:
            journal(f"      {nom}")
    journal(f"\n{bilan.deja_traites} e-mail(s) déjà traité(s) ignoré(s), {bilan.doublons} doublon(s), "
            f"{bilan.ecartes} PDF écarté(s) (pas des factures).")
    signaler({"etape": "termine"})
    return bilan


# ---------------------------------------------------------------------------
# Raccourci « Mes factures » sur le Bureau (ouvre l'outil d'un double-clic, sans console)
# ---------------------------------------------------------------------------
def creer_raccourci(script: Path) -> Path:
    if os.name != "nt":
        raise RuntimeError("Raccourci disponible uniquement sous Windows.")
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    cible = pythonw if pythonw.exists() else Path(sys.executable)
    icone = script.with_name("logo.ico")
    lien = dossier_bureau() / "Mes factures.lnk"
    q = lambda v: str(v).replace("'", "''")  # noqa: E731  (guillemets simples PowerShell)
    commande = (
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(lien)}');"
        f"$s.TargetPath='{q(cible)}';$s.Arguments='\"{q(script)}\" --ouvrir';"
        f"$s.WorkingDirectory='{q(script.parent)}';"
        f"$s.Description='Rassembler mes factures pour l''assurance';"
        + (f"$s.IconLocation='{q(icone)}';" if icone.exists() else "")
        + "$s.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", commande],
                   check=True, capture_output=True)
    return lien


# ---------------------------------------------------------------------------
# Ligne de commande
# ---------------------------------------------------------------------------
def main() -> None:
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="Télécharge les factures PDF de Gmail sur le Bureau.")
    parser.add_argument("--jours", type=int, default=365, help="période à remonter (défaut : 365)")
    parser.add_argument("--depuis", type=dt.date.fromisoformat, help="début de période, AAAA-MM-JJ (remplace --jours)")
    parser.add_argument("--jusqu-au", dest="jusqu_au", type=dt.date.fromisoformat, help="fin de période, AAAA-MM-JJ")
    parser.add_argument("--rescanner", action="store_true", help="réanalyse aussi les e-mails déjà traités")
    parser.add_argument("--essai", action="store_true", help="n'écrit aucun fichier, affiche seulement le tri")
    parser.add_argument("--tout", action="store_true", help="analyse tous les PDF reçus, sans pré-filtre Gmail")
    parser.add_argument("--ouvrir", action="store_true", help="ouvre le tableau de bord sans interroger Gmail")
    parser.add_argument("--index", action="store_true", help=f"régénère seulement « {NOM_HTML} »")
    parser.add_argument("--raccourci", action="store_true", help="crée le raccourci « Mes factures » sur le Bureau")
    parser.add_argument("--adresse", help="adresse Gmail à utiliser pour cette fois (défaut : le compte connecté)")
    parser.add_argument("--dossier", type=Path, default=None, help="dossier de destination (défaut : Bureau\\Factures)")
    args = parser.parse_args()

    if args.adresse and not (adresse := nettoyer_adresse(args.adresse)):
        sys.exit("Cette adresse e-mail ne semble pas correcte.")
    script = Path(__file__).resolve()
    depuis = args.depuis or (dt.date.today() - dt.timedelta(days=args.jours))

    if args.raccourci:
        print(f"Raccourci créé : {creer_raccourci(script)}")
        return

    def preparer(dossier: Path) -> None:
        dossier.mkdir(parents=True, exist_ok=True)
        if n := ranger_racine(dossier):
            print(f"{n} document(s) de la racine rangé(s) par catégorie.")

    compte = Compte(args.dossier or dossier_bureau() / NOM_DOSSIER, dossier_impose=bool(args.dossier), preparer=preparer)
    if not args.adresse:
        adresse = compte.lire() or ""
    compte_page = None if args.adresse else compte  # avec --adresse, le compte retenu n'est ni lu ni modifié

    if args.ouvrir:  # sans compte connecté, la page commence par demander l'adresse
        if adresse:
            preparer(compte.dossier(adresse))
        TableauDeBord(compte.dossier(adresse) if adresse else compte.base, adresse, script,
                      synchroniser=synchroniser, compte=compte_page).lancer()
        return
    if args.index:
        adresse = adresse or compte.proposition()
        dossier = compte.dossier(adresse) if adresse else compte.base
        preparer(dossier)
        print(f"Tableau de bord généré : {ecrire_html(dossier, adresse, script)}")
        return

    while not adresse:
        try:
            adresse = nettoyer_adresse(input("Votre adresse Gmail : "))
        except EOFError:
            sys.exit("Indiquez une adresse avec --adresse.")
        if not adresse:
            print("Cette adresse ne semble pas correcte.")
    dossier = compte.dossier(adresse) if args.essai or args.adresse else compte.connecter(adresse)

    mot_de_passe = os.environ.get("GMAIL_MOT_DE_PASSE_APP") or getpass.getpass(
        f"Mot de passe d'application Google pour {adresse} (rien ne s'affiche) : "
    )
    mot_de_passe = mot_de_passe.replace(" ", "").strip()
    try:
        synchroniser(adresse, mot_de_passe, dossier, depuis, args.jusqu_au,
                     tout=args.tout, essai=args.essai, rescanner=args.rescanner)
    except ErreurConnexion as e:
        sys.exit(str(e))

    if args.essai:
        return
    print(f"\nTableau de bord : {ecrire_html(dossier, adresse, script)}")
    try:
        reponse = input("Ouvrir le tableau de bord maintenant (envoi + Explorateur) ? [O/n] ").strip().lower()
    except EOFError:
        reponse = "n"
    if reponse in ("", "o", "oui", "y", "yes"):
        TableauDeBord(dossier, adresse, script, mot_de_passe, synchroniser=synchroniser, compte=compte_page).lancer()
    else:
        print(f'Pour l\'ouvrir plus tard :  python "{script}" --ouvrir')


if __name__ == "__main__":
    main()
