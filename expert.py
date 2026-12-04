#!/usr/bin/env python3
"""
Espace expert : suivi de la collecte des pièces, dossier par dossier.

  python expert.py              # ouvre l'espace expert dans le navigateur
  python expert.py --raccourci  # crée l'icône « Espace expert » sur le Bureau

Tout reste sur cet ordinateur, dans « Dossiers sinistrés » sur le Bureau : un dossier par assuré, avec son
suivi (suivi.json) et les pièces reçues. La liste des pièces à fournir après un incendie se modifie dans
pieces_a_fournir.csv (avec Excel).

Le PDF envoyé par l'assuré depuis « Mes factures » contient une fiche de suivi (fenyx.json) : quand l'expert
dépose ce PDF, le bon dossier est retrouvé et mis à jour.

L'expert peut aussi déposer un contrat d'habitation ou un inventaire des biens (modèle MAIF rempli) : un dossier est créé.

Chaque dossier porte l'adresse e-mail de l'assuré. Quand il se connecte à « Mes factures » avec cette adresse, l'outil
trouve le dossier tout seul (/assure), y lit les pièces demandées et y dépose les siennes (/lien/<clé>, une clé que
personne n'a à copier). Par défaut, cela marche sur cet ordinateur ; l'expert peut l'ouvrir au réseau Wi-Fi, et
accepte alors chaque nouvel ordinateur.

Quand toutes les pièces obligatoires sont validées, l'expert peut générer un rapport (rapport.py) : Gemini rédige un
projet, l'expert le relit et le corrige, puis crée le PDF.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import html
import json
import mimetypes
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import inventaire as moteur_inventaire
from compte import FICHIER_COMPTE, nettoyer_adresse
from tableau_de_bord import (APPEL_WIFI, FICHIER_SUIVI, PAGE_MISE_A_JOUR, PORT_WIFI, SIGNATURES, VERSION, PdfReader, PdfWriter,
                             _Gestionnaire, _Serveur, _texte, a_jour, code_demande, deja_ouvert, ip_reseau_local,
                             nom_de_fichier_sur, normaliser, vers_corbeille)

APP_ID = "fenyx-expert"
PORTS = (8785, 8786, 8787, 0)
ATTENTE_DEMANDE = 60             # secondes sans nouvelle avant d'oublier une demande d'accès
RE_CLE = re.compile(r"[A-Za-z0-9_-]{32}")
ICI = Path(__file__).resolve().parent
NOM_RACINE = "Dossiers sinistrés"
NOM_SUIVI = "suivi.json"
DELAI_RELANCE = 7               # jours sans nouvelle avant de conseiller une relance
LIMITE_FICHIER = 40 * 1024 * 1024
STATUTS = ("manquante", "recue", "validee", "refusee", "sans_objet")
ETAPES = ("a_contacter", "en_attente", "en_cours", "a_verifier", "complet", "clos")
CHAMPS = {"nom": 120, "telephone": 40, "email": 200, "adresse": 300, "assureur": 120, "numero": 80, "notes": 5000}
RE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
RE_ID = re.compile(r"[0-9a-f]{12}")
FICHIER_CLE = FICHIER_COMPTE.with_name("gemini.txt")  # clé Gemini saisie par l'expert, hors du projet et des dossiers
RE_CLE_GEMINI = re.compile(r"[A-Za-z0-9_.-]{20,200}")
NOM_RAPPORT = "Rapport d'expertise.pdf"


def analyser_piece(fichier: Path, code: str) -> dict | None:
    """Avis de la brique d'IA (ia_documents.py) sur une pièce reçue. Jamais bloquant : None en cas de souci."""
    try:
        import ia_documents
        r = ia_documents.analyser(fichier, attendu=code)
        return {k: r[k] for k in ("type", "type_nom", "confiance", "par", "montant", "date", "a_verifier", "correspond", "origine") if k in r}
    except Exception:
        return None


def examiner_origine(fichier: Path) -> dict:
    """Marques d'IA d'un fichier, quand l'analyse complète n'a pas été faite."""
    import origine_ia
    if fichier.suffix.lower() == ".pdf" and lire_fiche(fichier.read_bytes()):
        return {"niveau": "lignes"}  # envoi de « Mes factures » : l'indication est donnée justificatif par justificatif
    try:
        import ia_documents
        texte = ia_documents.lire_texte(fichier)[0]
    except Exception:
        texte = ""
    return origine_ia.examiner(fichier, texte)


def maintenant() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _date(v) -> str:
    v = _texte(v, 10)
    try:
        return dt.date.fromisoformat(v).isoformat() if RE_DATE.fullmatch(v) else ""
    except ValueError:
        return ""


def _nombre(v) -> float | None:
    return round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 10**9 else None


# ---------------------------------------------------------------------------
# Pièces à fournir
# ---------------------------------------------------------------------------
def lire_referentiel(chemin: Path = ICI / "pieces_a_fournir.csv") -> list[dict]:
    brut = chemin.read_bytes()
    try:
        texte = brut.decode("utf-8-sig")
    except UnicodeDecodeError:  # Excel enregistre souvent dans le codage de Windows
        texte = brut.decode("cp1252", "replace")
    lignes = []
    for l in csv.DictReader(texte.splitlines(), delimiter=";"):
        l = {k: (v or "").strip() for k, v in l.items() if isinstance(k, str) and not isinstance(v, list)}
        if l.get("code") and l.get("piece"):
            lignes.append({"code": l["code"], "nom": l["piece"], "de": l.get("a_demander_a") or "Assuré",
                           "condition": l.get("condition", ""), "obligatoire": normaliser(l.get("obligatoire", "")) == "oui",
                           "aide": l.get("aide", "")})
    return lignes


def pieces_attendues(dossier: dict, referentiel: list[dict]) -> list[dict]:
    conditions = {"", dossier.get("occupation")} | ({"pret"} if dossier.get("pret") else set())
    return [r for r in referentiel if r["condition"] in conditions]


def ajuster_pieces(dossier: dict, referentiel: list[dict]) -> None:
    """Met la liste en accord avec le logement et le prêt, sans jamais perdre une pièce déjà traitée."""
    attendues = pieces_attendues(dossier, referentiel)
    actuelles = {p["code"]: p for p in dossier["pieces"]}
    liste = []
    for r in attendues:
        p = actuelles.pop(r["code"], None) or {"code": r["code"], "statut": "manquante", "maj_le": "", "motif": "", "fichiers": []}
        liste.append({**p, **{k: r[k] for k in ("nom", "de", "obligatoire", "aide")}})
    liste += [p for p in actuelles.values()
              if p["code"].startswith("perso-") or p["statut"] != "manquante" or p["fichiers"]]
    dossier["pieces"] = liste


# ---------------------------------------------------------------------------
# Historique : ce qui a changé, en clair
# ---------------------------------------------------------------------------
NOMS_CHAMPS = {"nom": "Nom", "email": "Adresse e-mail", "telephone": "Téléphone", "adresse": "Adresse du sinistre", "assureur": "Assureur",
               "numero": "Numéro de sinistre", "date_sinistre": "Date de l'incendie", "date_limite": "Échéance",
               "occupation": "Logement", "pret": "Prêt immobilier", "notes": "Notes"}


def _en_clair(champ: str, v) -> str:
    if champ == "occupation":
        return "locataire" if v == "locataire" else "propriétaire"
    if champ == "pret":
        return "en cours" if v else "aucun"
    if champ.startswith("date_") and v:
        return dt.date.fromisoformat(v).strftime("%d/%m/%Y")
    return f"{v[:117]}…" if len(v) > 118 else v


def decrire_changements(avant: dict, apres: dict) -> list[str]:
    lignes = []
    for k, nom in NOMS_CHAMPS.items():
        va, vb = avant.get(k) or "", apres.get(k) or ""
        a, b = _en_clair(k, va), _en_clair(k, vb)
        if va == vb:
            continue
        if k == "notes":  # trop long pour montrer l'avant et l'après
            lignes.append("Notes modifiées" if a and b else "Notes ajoutées" if b else "Notes effacées")
        else:
            lignes.append(f"{nom} : {a or 'vide'} → {b or 'vide'}")
    anciennes, nouvelles = ({p["code"]: p["nom"] for p in x["pieces"]} for x in (avant, apres))
    lignes += [f"Pièce demandée en plus : {n}" for c, n in nouvelles.items() if c not in anciennes]
    lignes += [f"Pièce retirée de la liste : {n}" for c, n in anciennes.items() if c not in nouvelles]
    return lignes


def _euros(v: float | None) -> str:
    return "montant inconnu" if v is None else f"{v:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00") + " €"


# ---------------------------------------------------------------------------
# État d'avancement
# ---------------------------------------------------------------------------
def resumer(d: dict, aujourd_hui: dt.date | None = None) -> dict:
    aujourd_hui = aujourd_hui or dt.date.today()
    requises = [p for p in d["pieces"] if p["obligatoire"] and p["statut"] != "sans_objet"]
    validees = [p for p in requises if p["statut"] == "validee"]
    recues = [p for p in requises if p["statut"] == "recue"]
    manquantes = [p for p in requises if p["statut"] in ("manquante", "refusee")]
    a_verifier = [p for p in d["pieces"] if p["statut"] == "recue"]
    chez_assure = [p for p in manquantes if p["de"] != "Assureur"]
    contacts = [e["le"] for e in d["evenements"] if e["type"] == "contact"]
    mouvements = [e["le"] for e in d["evenements"] if e["type"] in ("contact", "reception")] + [x for x in [d.get("relie_le")] if x]
    joint = bool(contacts or d.get("relie_le"))  # l'assuré sait ce qu'il doit fournir
    if d["clos_le"]:
        etape = "clos"
    elif a_verifier:
        etape = "a_verifier"
    elif not manquantes:
        etape = "complet"
    elif not joint and chez_assure:
        etape = "a_contacter"
    elif any(p["statut"] == "validee" or p["fichiers"] for p in d["pieces"]
             if p["de"] != "Assureur" and not (p["code"] == "inventaire" and d.get("biens"))):  # fourni par l'expert
        etape = "en_cours"
    else:
        etape = "en_attente"
    silence = (aujourd_hui - dt.date.fromisoformat(max(mouvements)[:10])).days if mouvements else None
    reste = (dt.date.fromisoformat(d["date_limite"]) - aujourd_hui).days if d["date_limite"] else None
    ouvert = etape not in ("clos", "complet")
    return {"etape": etape, "requises": len(requises), "validees": len(validees), "recues": len(recues),
            "manquantes": [p["nom"] for p in manquantes], "a_verifier": len(a_verifier), "silence": silence,
            "a_relancer": bool(ouvert and joint and chez_assure and silence is not None and silence >= DELAI_RELANCE),
            "nb_contacts": len(contacts), "dernier_contact": max(contacts, default=""),
            "jours_restants": reste if ouvert else None, "en_retard": bool(ouvert and reste is not None and reste < 0),
            "total_justifie": round(sum(j["montant"] or 0 for j in d["justificatifs"]), 2)}


# ---------------------------------------------------------------------------
# Fiche de suivi contenue dans le PDF de l'assuré
# ---------------------------------------------------------------------------
def lire_fiche(pdf: bytes) -> dict | None:
    """Fiche de suivi écrite par « Mes factures » ; contenu venu de l'extérieur, donc entièrement filtré."""
    try:
        import origine_ia
        jointes = PdfReader(BytesIO(pdf), strict=False).attachments
        brut = json.loads(jointes[FICHIER_SUIVI][0].decode("utf-8"))
        if not isinstance(brut, dict) or brut.get("format") != 1:
            return None
        lignes = []
        for l in (brut.get("justificatifs") or [])[:500]:
            if isinstance(l, dict) and re.fullmatch(r"[0-9a-f]{16}", str(l.get("id"))):
                lignes.append({"id": l["id"], "objet": _texte(l.get("objet"), 200), "nature": _texte(l.get("nature"), 60),
                               "date": _date(l.get("date")), "magasin": _texte(l.get("magasin"), 120), "montant": _nombre(l.get("montant")),
                               "biens": [_texte(b, 200) for b in (l.get("biens") or [])[:50] if isinstance(b, str)],
                               "origine": origine_ia.nettoyer(l.get("origine"))})
        inv = brut.get("inventaire")
        if isinstance(inv, dict):
            inv = {k: _nombre(inv.get(k)) or 0 for k in ("nb", "total", "justifies")}
        else:
            inv = None
        return {"nom": _texte(brut.get("nom"), 120).strip(), "numero": _texte(brut.get("numero"), 80).strip(),
                "date_sinistre": _date(brut.get("date_sinistre")), "justificatifs": lignes, "inventaire": inv}
    except Exception:  # PDF abîmé ou sans fiche
        return None


def _lots(lecteur) -> list[list[int]]:
    """Pages regroupées par document d'origine : dans un PDF assemblé, seules les pages d'un même document partagent
    des éléments (polices, images…). Un document peut être coupé en plusieurs lots, jamais deux documents réunis."""
    from pypdf.generic import IndirectObject

    def elements(page) -> set[int]:
        vus, pile = set(), [page.raw_get(k) for k in ("/Resources", "/Contents") if k in page]
        while pile:
            o = pile.pop()
            if isinstance(o, IndirectObject):
                if o.idnum in vus:
                    continue
                vus.add(o.idnum)
                o = o.get_object()
            if isinstance(o, dict):
                pile += [o.raw_get(k) for k in o if k not in ("/Parent", "/P")]
            elif isinstance(o, list):
                pile += list(o)
        return vus

    lots: list[tuple[list[int], set[int]]] = []
    for n, page in enumerate(lecteur.pages):
        pages, vus = [n], elements(page)
        while any(vus & v for _, v in lots):  # une page intercalée peut ne rien partager : le lot reste d'un seul tenant
            p, v = lots.pop()
            pages, vus = p + pages, vus | v
        lots.append((pages, vus))
    return [p for p, _ in lots]


def pages_par_ligne(pdf: bytes, connues: list[dict] = ()) -> dict[str, list[int]]:
    """Pages de chaque justificatif dans un envoi de « Mes factures », par identifiant. Dans le doute, la ligne est omise.
    connues : justificatifs du dossier, pour un PDF déjà séparé, qui n'a plus de fiche de suivi."""
    try:
        lecteur = PdfReader(BytesIO(pdf), strict=False)
        nb = len(lecteur.pages)
        if FICHIER_SUIVI in lecteur.attachments:
            lignes = json.loads(lecteur.attachments[FICHIER_SUIVI][0].decode("utf-8"))["justificatifs"]
            if all("pages" in l for l in lignes):
                return {l["id"]: list(range(*l["pages"])) for l in lignes
                        if l["pages"] and 0 <= l["pages"][0] < l["pages"][1] <= nb}
            idents = [l["id"] for l in lignes]
        else:
            idents = None
        premiere, garde = lecteur.pages[0].extract_text() or "", []
        lots = _lots(lecteur)
        if premiere.startswith("Justificatifs d'achat"):
            garde = lots.pop(0)
        if idents is None:
            plat = lambda v: re.sub(r"\s+", " ", v)  # noqa: E731
            if garde:  # lignes du tableau de la page de garde ; les photos sont dans l'autre PDF
                textes, n = [], 1
                for ligne in "\n".join(lecteur.pages[p].extract_text() or "" for p in garde).splitlines():
                    if ligne.startswith(f"{n} "):
                        textes.append(plat(ligne))
                        n += 1
                if len(textes) != len(lots):
                    textes = [t for t in textes if " Photo de " not in t]
            elif re.match(r"\s*N° \d+ — Photo", premiere):
                lots = [[n] for n in range(nb)]  # une photo par page, avec sa légende
                textes = [plat(p.extract_text() or "") for p in lecteur.pages]
            else:
                return {}

            def qui(texte: str) -> str:
                trouves = {j["id"] for j in connues if plat(j["objet"] or "—")[:18] in texte and j["nature"][:12] in texte
                           and (not garde or j["montant"] is None or f"{j['montant']:,.2f}".replace(",", " ").replace(".", ",") in texte)}
                return trouves.pop() if len(trouves) == 1 else ""
            idents = [qui(t) for t in textes]
        return {i: l for i, l in zip(idents, lots) if i} if len(idents) == len(lots) else {}
    except Exception:  # PDF abîmé, ou modifié depuis
        return {}


def extraire_pages(fichier: Path, pages: list[int]) -> bytes | None:
    try:
        sortie, tampon = PdfWriter(), BytesIO()
        sortie.append(PdfReader(str(fichier), strict=False), pages=list(pages))
        sortie.write(tampon)
        return tampon.getvalue()
    except Exception:
        return None


def separer_envoi(pdf: bytes) -> tuple[bytes, bytes, list[int], list[int]] | None:
    """(factures, photos, pages des factures, pages des photos) : l'envoi de « Mes factures » est un seul PDF, alors que l'expert attend deux pièces.
    None s'il n'y a pas les deux, ou si les pages des photos ne sont pas retrouvées."""
    try:
        lecteur = PdfReader(BytesIO(pdf), strict=False)
        lignes = json.loads(lecteur.attachments[FICHIER_SUIVI][0].decode("utf-8"))["justificatifs"]
        nb, photos = len(lecteur.pages), set()
        for i, l in enumerate(lignes, 1):
            if not str(l["nature"]).startswith("Photo"):
                continue
            if "pages" in l:
                pages = range(*l["pages"]) if l["pages"] else ()
            else:  # envoi plus ancien : la page de la photo porte une légende
                legende = re.compile(rf"\s*N° {i} — Photo")
                pages = [n for n in range(nb) if legende.match(lecteur.pages[n].extract_text() or "")]
            if len(pages) == 0 or not all(0 <= n < nb for n in pages):
                return None
            photos |= set(pages)
        if not photos or all(str(l["nature"]).startswith("Photo") for l in lignes):
            return None
        sorties = []
        parts = [n for n in range(nb) if n not in photos], sorted(photos)  # la page de garde reste avec les factures
        for choix in parts:
            sortie, tampon = PdfWriter(), BytesIO()
            sortie.append(lecteur, pages=choix)
            sortie.write(tampon)
            sorties.append(tampon.getvalue())
        return (*sorties, *parts)
    except Exception:
        return None


def deviner(lu: dict) -> dict:
    """Ce que l'inventaire permet de préremplir ; l'expert vérifie ensuite."""
    nom = re.split(r"\s[–—-]\s|,", lu["titulaire"])[0].strip()
    texte = normaliser(lu["description"])
    if re.search(r"\bloue|\blocataire|\bbailleur|\ben location", texte):
        occupation = "locataire"
    else:
        occupation = "proprietaire"
    return {"nom": nom or "Assuré à identifier", "occupation": occupation, "notes": lu["description"]}


def _cle(v: str) -> str:
    return re.sub(r"[^a-z0-9]", "", normaliser(v))


def _cle_nom(v: str) -> tuple[str, ...]:
    return tuple(sorted(re.findall(r"[a-z0-9]+", normaliser(v))))


class EspaceExpert:
    def __init__(self, racine: Path, cle_gemini: str = "", fichier_cle: Path | None = None):
        self.cle_gemini = cle_gemini    # sert seulement au rapport, jamais au second avis sur les pièces
        self.fichier_cle = fichier_cle  # None : la clé saisie n'est pas gardée (démonstration, tests)
        self._contrat_lu: tuple[str, dict] = ("", {})  # dernier contrat lu (empreinte, contenu)
        self._rapports: set[str] = set()  # dossiers dont le rapport est en cours de rédaction
        racine.mkdir(parents=True, exist_ok=True)
        self.racine = racine.resolve()
        self.jeton = secrets.token_urlsafe(32)
        self.port: int | None = None
        self._serveur: _Serveur | None = None
        self._serveur_reseau: _Serveur | None = None
        self.ip: str | None = None  # forcée pour les tests ; sinon détectée
        self.port_reseau = PORT_WIFI
        self.reseau: str | None = None  # « adresse:port » quand l'accès est ouvert au Wi-Fi
        self._annonce: socket.socket | None = None  # répond aux « Mes factures » qui cherchent l'expert sur le Wi-Fi
        self._demandes: dict[str, dict] = {}        # ordinateurs du Wi-Fi qui attendent l'accord de l'expert
        self._verrou = threading.RLock()
        self._derniere = time.monotonic()

    def activite(self) -> None:
        self._derniere = time.monotonic()

    # -- lecture et écriture -----------------------------------------------------
    def _tous(self) -> list[tuple[Path, dict]]:
        trouves = []
        for f in sorted(self.racine.glob(f"*/{NOM_SUIVI}")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if RE_ID.fullmatch(d["id"]):
                    trouves.append((f.parent, d))
            except (OSError, ValueError, KeyError, TypeError):
                print(f"  Suivi illisible, ignoré : {f}")
        return trouves

    def _trouver(self, ident) -> tuple[Path, dict]:
        for chemin, d in self._tous():
            if d["id"] == ident:
                return chemin, d
        raise Refus(404, "Ce dossier est introuvable : il a peut-être été supprimé.")

    def _ecrire(self, chemin: Path, d: dict) -> None:
        (chemin / "pieces").mkdir(parents=True, exist_ok=True)
        temporaire = chemin / (NOM_SUIVI + ".tmp")
        temporaire.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        for essai in range(6):
            try:
                os.replace(temporaire, chemin / NOM_SUIVI)  # jamais de suivi à moitié écrit
                break
            except PermissionError:  # fichier tenu un instant par Windows (antivirus, indexation)
                if essai == 5:
                    raise
                time.sleep(0.1)

    def donnees(self) -> dict:
        with self._verrou:
            self._oublier_demandes()
            attente = lambda d: [{"demande": k, "code": code_demande(k)} for k, v in self._demandes.items()
                                 if v["id"] == d["id"] and v["accord"] is None]
            return {"dossiers": [{**{k: v for k, v in d.items() if k != "cle"}, "resume": resumer(d), "demandes": attente(d)}
                                 for _, d in self._tous()],
                    "delai_relance": DELAI_RELANCE, "reseau": self.reseau, "gemini": bool(self.cle_gemini)}

    # -- accès de l'assuré ---------------------------------------------------------
    def acces(self, corps: dict) -> dict:
        """Réglage du Wi-Fi, ou réponse de l'expert à un ordinateur qui demande l'accès."""
        if "reseau" in corps:
            self.ouvrir_reseau() if corps["reseau"] else self.fermer_reseau()
            (self.racine / "reglages.json").write_text(json.dumps({"reseau": bool(self.reseau)}), encoding="utf-8")
        elif corps.get("demande"):
            v = self._demandes.get(corps["demande"])
            if not v:
                raise Refus(409, "Cette demande a expiré. L'assuré doit relancer la recherche dans « Mes factures ».")
            v["accord"] = corps.get("accepter") is True
            chemin, d = self._trouver(v["id"])
            self._noter(d, "note", "Accès depuis un autre ordinateur " + ("accepté" if v["accord"] else "refusé"),
                        details=[f"Code affiché : {code_demande(corps['demande'])}"])
            self._ecrire(chemin, d)
        return {}

    def _oublier_demandes(self) -> None:
        limite = time.monotonic() - ATTENTE_DEMANDE
        self._demandes = {k: v for k, v in self._demandes.items() if v["vu"] > limite}

    def _par_adresse(self, adresse: str) -> tuple[Path, dict] | None:
        """Le dossier ouvert avec cette adresse, sinon le dernier clôturé."""
        siens = [(c, d) for c, d in self._tous() if nettoyer_adresse(d["email"]) == adresse]
        return max(siens, key=lambda x: (not x[1]["clos_le"], x[1]["cree_le"]), default=None)

    def connexion_assure(self, corps: dict, distant: bool) -> dict:
        """« Mes factures » demande le dossier de l'adresse connectée. Par le Wi-Fi, l'expert doit accepter l'ordinateur :
        n'importe qui peut taper une adresse. La réponse y est la même quand aucun dossier n'existe."""
        adresse = nettoyer_adresse(corps.get("adresse"))
        if not adresse:
            raise Refus(400, "Adresse e-mail non valable.")
        trouve = self._par_adresse(adresse)
        if distant:
            demande = corps.get("demande")
            if not isinstance(demande, str) or not RE_CLE.fullmatch(demande):
                raise Refus(400, "Demande non valable.")
            self._oublier_demandes()
            if not trouve:
                return {"attente": True}
            d, connue = trouve[1], corps.get("cle")
            if not (isinstance(connue, str) and RE_CLE.fullmatch(connue) and d.get("cle") and secrets.compare_digest(connue, d["cle"])):
                v = self._demandes.get(demande)
                if v is None:
                    if sum(x["id"] == d["id"] for x in self._demandes.values()) >= 3:
                        return {"attente": True}
                    v = self._demandes[demande] = {"id": d["id"], "accord": None}
                v["vu"] = time.monotonic()
                if v["accord"] is False:
                    raise Refus(403, "Votre expert a refusé cette demande. Contactez-le pour vérifier votre adresse e-mail.")
                if not v["accord"] or v["id"] != d["id"]:
                    return {"attente": True}
        elif not trouve:
            raise Refus(404, "Aucun dossier n'est ouvert avec cette adresse.")
        chemin, d = trouve
        if not d.get("cle"):
            d["cle"] = secrets.token_urlsafe(24)
            self._ecrire(chemin, d)
        return {"cle": d["cle"]}

    def ouvrir_reseau(self) -> None:
        if self._serveur_reseau:
            return
        ip = self.ip or ip_reseau_local()
        if not ip:
            raise Refus(409, "Cet ordinateur n'est connecté à aucun réseau Wi-Fi.")
        gestionnaire = type("GestionnaireWifi", (_GestionnaireExpert,), {"tdb": self, "distant": True})
        try:
            self._serveur_reseau = _Serveur((ip, self.port_reseau), gestionnaire)
        except OSError:
            raise Refus(409, "L'accès par le Wi-Fi n'a pas pu être ouvert. Redémarrez l'espace expert, puis réessayez.") from None
        self.reseau = f"{ip}:{self._serveur_reseau.server_address[1]}"
        threading.Thread(target=self._serveur_reseau.serve_forever, daemon=True).start()
        self._annonce = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._annonce.bind((ip, self.port_reseau))
        except OSError:
            self.fermer_reseau()
            raise Refus(409, "L'accès par le Wi-Fi n'a pas pu être ouvert. Redémarrez l'espace expert, puis réessayez.") from None
        threading.Thread(target=self._repondre, args=(self._annonce, self._serveur_reseau.server_address[1]), daemon=True).start()

    @staticmethod
    def _repondre(prise: socket.socket, port: int) -> None:
        """Indique seulement qu'un espace expert est ouvert ici ; rien sur les dossiers."""
        while True:
            try:
                message, de = prise.recvfrom(64)
                if message == APPEL_WIFI:
                    prise.sendto(b"%s %d" % (APPEL_WIFI, port), de)
            except ConnectionResetError:  # Windows : le précédent destinataire est déjà parti
                continue
            except OSError:
                return  # accès refermé

    def fermer_reseau(self) -> None:
        annonce, self._annonce = self._annonce, None
        if annonce:
            annonce.close()
        self._demandes.clear()
        serveur, self._serveur_reseau, self.reseau = self._serveur_reseau, None, None
        if serveur:
            serveur.shutdown()
            serveur.server_close()

    def par_cle(self, cle: str) -> tuple[Path, dict]:
        if RE_CLE.fullmatch(cle or ""):
            for chemin, d in self._tous():
                if d.get("cle") and secrets.compare_digest(d["cle"], cle):
                    return chemin, d
        raise Refus(404, "Ce dossier n'est plus relié à votre adresse. Contactez votre expert.")

    @staticmethod
    def vue_assure(d: dict) -> dict:
        """Seules informations visibles par l'assuré : ni notes, ni historique, ni pièces de l'assureur."""
        return {"nom": d["nom"], "numero": d["numero"], "date_sinistre": d["date_sinistre"],
                "clos": bool(d["clos_le"]), "inventaire": d.get("inventaire_id", "") if d.get("inventaire_pdf") else "",
                "pieces": [{**{k: p[k] for k in ("code", "nom", "de", "obligatoire", "aide", "statut", "motif")}, "nb": len(p["fichiers"])}
                           for p in d["pieces"] if p["de"] != "Assureur" and p["statut"] != "sans_objet"]}

    def relier(self, cle: str) -> dict:
        chemin, d = self.par_cle(cle)
        if not d.get("relie_le"):
            d["relie_le"] = maintenant()
            self._ecrire(chemin, d)
        return self.vue_assure(d)

    def recevoir_assure(self, cle: str, action: str, donnees: bytes, nom: str, code: str) -> dict:
        _, d = self.par_cle(cle)
        if d["clos_le"]:
            raise Refus(409, "Votre expert a clôturé ce dossier : il n'accepte plus de documents.")
        if action == "dossier":
            fiche = lire_fiche(donnees)
            if fiche is None:
                raise Refus(422, "Ce dossier n'a pas pu être lu par l'espace expert.")
            self.importer(donnees, nom, d["id"], complet=True)
        else:
            p = self._piece(d, code)
            if p["de"] == "Assureur":
                raise Refus(404, "Cette pièce n'est pas dans le dossier.")
            if p["statut"] == "validee":
                raise Refus(409, "Votre expert a déjà validé cette pièce.")
            self.joindre(donnees, nom, d["id"], code, "envoyée par l'assuré")
        return self.vue_assure(self.par_cle(cle)[1])

    @staticmethod
    def _noter(d: dict, genre: str, quoi: str, details: list[str] = (), fichiers: list[str] = ()) -> None:
        e = {"le": maintenant(), "type": genre, "quoi": quoi}
        if details:
            e["details"] = [*details[:30], *([f"et {len(details) - 30} autres"] if len(details) > 30 else [])]
        if fichiers:
            e["fichiers"] = list(fichiers)
        d["evenements"].append(e)

    # -- dossiers ------------------------------------------------------------------
    def enregistrer(self, corps: dict) -> dict:
        ident = corps.get("id")
        if ident:
            chemin, d = self._trouver(ident)
        else:
            d = {"id": secrets.token_hex(6), "cree_le": maintenant(), "clos_le": "", "exemple": False, "pieces": [],
                 "justificatifs": [], "inventaire": None, "evenements": [], "occupation": "proprietaire",
                 "pret": False, "date_sinistre": "", "date_limite": "", **{k: "" for k in CHAMPS}}
            chemin = None
        ancien = {**d, "pieces": list(d["pieces"])}
        for k, n in CHAMPS.items():
            if k in corps:
                d[k] = _texte(corps[k], n).strip()
        for k in ("date_sinistre", "date_limite"):
            if k in corps:
                d[k] = _date(corps[k])
        if corps.get("occupation") in ("proprietaire", "locataire"):
            d["occupation"] = corps["occupation"]
        if "pret" in corps:
            d["pret"] = corps["pret"] is True
        if not d["nom"]:
            raise Refus(400, "Indiquez le nom de l'assuré.")
        if not ident or "email" in corps:
            avant = self._trouver(ident)[1]["email"] if ident else ""
            d["email"] = nettoyer_adresse(d["email"])
            if not d["email"]:
                raise Refus(400, "Indiquez l'adresse e-mail de l'assuré : c'est avec elle qu'il accède à son dossier.")
            autre = next((x for _, x in self._tous() if x["id"] != ident and not x["clos_le"] and nettoyer_adresse(x["email"]) == d["email"]), None)
            if autre and not d["clos_le"]:
                raise Refus(409, f"Cette adresse est déjà celle du dossier en cours de {autre['nom']}.")
            if avant and nettoyer_adresse(avant) != d["email"]:  # l'ancienne adresse perd l'accès
                d.update(cle="", relie_le="")
        d["cle"] = d.get("cle") or secrets.token_urlsafe(24)
        ajuster_pieces(d, lire_referentiel())
        if chemin is None:
            chemin = self.racine / f"{nom_de_fichier_sur(d['nom'])} ({d['id'][:4]})"
            self._noter(d, "note", "Dossier créé")
        elif changements := decrire_changements(ancien, d):
            if ancien.get("relie_le") and not d["relie_le"]:
                changements.append("L'ancienne adresse e-mail n'a plus accès au dossier")
            self._noter(d, "note", "Dossier modifié", changements)
        self._ecrire(chemin, d)
        return {"id": d["id"]}

    def piece(self, corps: dict) -> dict:
        chemin, d = self._trouver(corps.get("id"))
        p = self._piece(d, corps.get("code"))
        statut = corps.get("statut")
        if statut not in STATUTS:
            raise Refus(400, "Statut inconnu.")
        motif = _texte(corps.get("motif"), 300).strip() if statut == "refusee" else ""
        if statut != p["statut"] or motif != p["motif"]:
            libelle = {"manquante": "remise en attente", "recue": "reçue", "validee": "validée",
                       "refusee": "à refaire", "sans_objet": "non nécessaire"}[statut]
            self._noter(d, "reception" if statut == "recue" else "piece", f"{p['nom']} : {libelle}{f' ({motif})' if motif else ''}")
            p.update(statut=statut, motif=motif, maj_le=maintenant())
            self._ecrire(chemin, d)
        return {}

    @staticmethod
    def _piece(d: dict, code) -> dict:
        p = next((p for p in d["pieces"] if p["code"] == code), None)
        if p is None:
            raise Refus(404, "Cette pièce n'est pas dans le dossier.")
        return p

    def ajouter_piece(self, corps: dict) -> dict:
        chemin, d = self._trouver(corps.get("id"))
        nom = _texte(corps.get("nom"), 150).strip()
        if not nom:
            raise Refus(400, "Indiquez le nom de la pièce.")
        d["pieces"].append({"code": f"perso-{secrets.token_hex(4)}", "nom": nom, "de": _texte(corps.get("de"), 60).strip() or "Assuré",
                            "obligatoire": True, "aide": "", "statut": "manquante", "maj_le": "", "motif": "", "fichiers": []})
        self._noter(d, "piece", f"{nom} : ajoutée à la liste")
        self._ecrire(chemin, d)
        return {}

    def contact(self, corps: dict) -> dict:
        chemin, d = self._trouver(corps.get("id"))
        canal = {"sms": "par SMS", "email": "par e-mail", "telephone": "par téléphone"}.get(corps.get("canal"))
        if not canal:
            raise Refus(400, "Indiquez comment l'assuré a été contacté.")
        premier = not any(e["type"] == "contact" for e in d["evenements"])
        self._noter(d, "contact", f"{'Première demande' if premier else 'Relance'} {canal}")
        self._ecrire(chemin, d)
        return {}

    def clore(self, corps: dict) -> dict:
        chemin, d = self._trouver(corps.get("id"))
        d["clos_le"] = maintenant() if corps.get("clos") else ""
        self._noter(d, "note", "Dossier clôturé" if d["clos_le"] else "Dossier rouvert")
        self._ecrire(chemin, d)
        return {}

    # -- rapport -------------------------------------------------------------------
    def generer_rapport(self, corps: dict) -> dict:
        """Projet de rapport rédigé par Gemini. Appelé sans le verrou : la réponse peut prendre une minute."""
        import rapport
        nouvelle = _texte(corps.get("cle"), 200).strip()
        if nouvelle and not RE_CLE_GEMINI.fullmatch(nouvelle):
            raise Refus(400, "Cette clé Gemini n'est pas valable. Copiez-la en entier, sans espace.")
        cle = nouvelle or self.cle_gemini
        if not cle:
            raise Refus(400, "Indiquez votre clé Gemini.")
        with self._verrou:
            chemin, d = self._trouver(corps.get("id"))
            r = resumer(d)
            if r["manquantes"] or r["a_verifier"]:
                raise Refus(409, "Le rapport se génère quand toutes les pièces obligatoires sont validées.")
            if d["id"] in self._rapports:
                raise Refus(409, "Le rapport de ce dossier est déjà en cours de rédaction.")
            self._rapports.add(d["id"])
        debut = maintenant()
        try:
            projet = rapport.rediger(rapport.rassembler(d, chemin), cle)
        except rapport.ErreurRapport as e:
            raise Refus(502, str(e)) from None
        finally:
            with self._verrou:
                self._rapports.discard(d["id"])
        with self._verrou:
            if nouvelle:  # gardée seulement si elle a fonctionné
                self.cle_gemini = nouvelle
                if self.fichier_cle:
                    self.fichier_cle.parent.mkdir(parents=True, exist_ok=True)
                    self.fichier_cle.write_text(nouvelle, encoding="utf-8")
            chemin, d = self._trouver(corps.get("id"))  # le dossier a pu changer entre-temps
            d["rapport"] = {**projet, "genere_le": debut, "pdf_le": "",
                            "modele": rapport.ia_documents.MODELE_GEMINI}
            self._noter(d, "rapport", "Projet de rapport rédigé avec Gemini")
            self._ecrire(chemin, d)
        return {"id": d["id"]}

    def enregistrer_rapport(self, corps: dict) -> dict:
        """Textes relus par l'expert : le PDF est créé (ou remplacé) dans le dossier de l'assuré."""
        import rapport
        chemin, d = self._trouver(corps.get("id"))
        if not d.get("rapport"):
            raise Refus(409, "Générez d'abord le rapport.")
        parties = rapport.nettoyer_parties(corps.get("parties"))
        try:
            pdf = rapport.construire_pdf(d, parties, _texte(corps.get("expert"), 200).strip(), d["rapport"]["modele"])
        except rapport.ErreurRapport as e:
            raise Refus(500, str(e)) from None
        try:
            (chemin / NOM_RAPPORT).write_bytes(pdf)
        except PermissionError:
            raise Refus(409, "Le rapport est ouvert dans un autre logiciel. Fermez-le, puis réessayez.") from None
        d["rapport"].update(parties=parties, a_controler=[], pdf_le=maintenant())
        self._noter(d, "rapport", "Rapport relu et enregistré en PDF")
        self._ecrire(chemin, d)
        return {}

    def pdf_rapport(self, ident: str) -> bytes | None:
        try:
            return (self._trouver(ident)[0] / NOM_RAPPORT).read_bytes()
        except (Refus, OSError):
            return None

    def supprimer(self, corps: dict) -> dict:
        chemin, _ = self._trouver(corps.get("id"))
        if not vers_corbeille(chemin):
            raise Refus(500, "Le dossier n'a pas pu être mis à la Corbeille. Fermez ses fichiers, puis réessayez.")
        return {}

    def explorer(self, corps: dict) -> dict:
        chemin = self._trouver(corps["id"])[0] if corps.get("id") else self.racine
        subprocess.Popen(f'explorer "{chemin}"')
        return {}

    # -- fichiers reçus --------------------------------------------------------------
    def _ranger(self, chemin: Path, donnees: bytes, nom: str) -> str:
        ext = next((e for s, e in SIGNATURES.items() if donnees.startswith(s)), None)
        if ext is None:
            raise Refus(415, "Seuls les documents PDF et les photos (JPEG, PNG) sont acceptés.")
        (chemin / "pieces").mkdir(parents=True, exist_ok=True)
        base, n = f"{dt.date.today().isoformat()} {nom_de_fichier_sur(nom)}", 1
        cible = chemin / "pieces" / f"{base}.{ext}"
        while cible.exists():
            if cible.read_bytes() == donnees:
                return cible.name
            n += 1
            cible = chemin / "pieces" / f"{base} ({n}).{ext}"
        cible.write_bytes(donnees)
        return cible.name

    def _recevoir(self, d: dict, code: str, fichier: str, chemin: Path | None = None) -> None:
        p = next((p for p in d["pieces"] if p["code"] == code), None)
        if p is None:
            return
        if fichier not in [f["nom"] for f in p["fichiers"]]:
            entree = {"nom": fichier, "le": maintenant()}
            if code in ("justificatifs", "photos") and not chemin:
                entree["origine"] = {"niveau": "lignes"}  # envoi de « Mes factures » : l'indication est dans le tableau des justificatifs
            avis = analyser_piece(chemin / "pieces" / fichier, code) if chemin else None
            if avis:
                entree["origine"] = avis.pop("origine")
                entree["ia"] = avis
                if avis.get("correspond") is False:
                    self._noter(d, "piece", f"{p['nom']} : le document « {fichier} » ressemble plutôt à : "
                                            f"{avis['type_nom']} ({round(avis['confiance'] * 100)} %). À vérifier.", fichiers=[fichier])
            p["fichiers"].append(entree)
        p.update(statut="recue", motif="", maj_le=maintenant())

    def joindre(self, donnees: bytes, nom: str, ident: str, code: str, quoi: str = "reçue") -> dict:
        chemin, d = self._trouver(ident)
        p = self._piece(d, code)
        if code == "inventaire" and quoi == "reçue":  # ajouté par l'expert sur la ligne de l'inventaire : la liste des biens est lue
            with contextlib.suppress(ValueError):
                moteur_inventaire.lire_inventaire(donnees)
                return self.importer_inventaire(donnees, nom, ident)
        fichier = self._ranger(chemin, donnees, nom)
        self._recevoir(d, code, fichier, chemin)
        self._noter(d, "reception", f"{p['nom']} : {quoi}", fichiers=[fichier])
        self._ecrire(chemin, d)
        return {"id": ident}

    def importer_inventaire(self, donnees: bytes, nom: str, ident: str, infos: dict | None = None) -> dict:
        """Inventaire des biens rempli : crée le dossier (ou complète celui qui est ouvert)."""
        try:
            lu = moteur_inventaire.lire_inventaire(donnees)
        except ValueError as e:
            return self.importer_contrat(donnees, nom, ident, infos, str(e))
        empreinte = hashlib.sha256(donnees).hexdigest()[:16]
        if not ident:
            for _, d in self._tous():
                if d.get("inventaire_id") == empreinte:
                    return {"id": d["id"], "nom": d["nom"], "deja": True}
        cree = not ident or ident == "nouveau"
        if cree:
            if not infos:  # l'inventaire n'indique pas l'adresse e-mail : l'expert complète d'abord
                return {"a_completer": {**deviner(lu), "biens": len(lu["biens"])}}
            ident = self.enregistrer({**deviner(lu), **infos, "id": None})["id"]
        chemin, d = self._trouver(ident)
        d["inventaire_pdf"] = self._ranger(chemin, donnees, nom)
        d["inventaire_id"] = empreinte
        d["biens"] = [{k: b[k] for k in ("id", "piece", "libelle", "valeur")} for b in lu["biens"]]
        d["inventaire"] = {"nb": len(d["biens"]), "total": lu["total"], "justifies": self._justifies(d), "recu_le": maintenant()}
        self._recevoir(d, "inventaire", d["inventaire_pdf"])
        for p in d["pieces"]:
            if p["code"] == "inventaire":
                p["statut"] = "validee"  # déposé par l'expert lui-même
        self._noter(d, "piece", f"Inventaire ajouté : {len(d['biens'])} biens",
                    [f"Valeur déclarée : {_euros(lu['total'])}"], [d["inventaire_pdf"]])
        self._ecrire(chemin, d)
        return {"id": ident, "nom": d["nom"], "cree": cree, "biens": len(d["biens"])}

    def importer_contrat(self, donnees: bytes, nom: str, ident: str, infos: dict | None, erreur: str) -> dict:
        """Contrat d'habitation (assurance ou location) : crée le dossier, ou s'ajoute à celui qui est ouvert.
        erreur : ce qui empêche de le lire comme un inventaire."""
        import contrat
        import origine_ia
        empreinte = hashlib.sha256(donnees).hexdigest()[:16]
        if self._contrat_lu[0] != empreinte:  # le même fichier revient une fois le formulaire rempli
            if not any(donnees.startswith(s) for s in SIGNATURES):
                raise Refus(415, "Seuls les documents PDF et les photos (JPEG, PNG) sont acceptés.")
            self._contrat_lu = (empreinte, contrat.lire(donnees))
        lu = self._contrat_lu[1]
        if not lu["code"]:
            if lu["type"] == "inventaire" or "vide" in erreur:
                raise Refus(422, erreur)
            if not lu["lisible"]:
                raise Refus(422, "Fényx n'a pas réussi à lire ce fichier. Essayez avec le PDF d'origine, ou choisissez « Créer un dossier à la main ».")
            raise Refus(422, "Ce fichier n'est ni un contrat d'habitation, ni un inventaire des biens. Si c'est une pièce, ouvrez le dossier "
                             "de l'assuré et ajoutez-la sur la bonne ligne. Sinon, choisissez « Créer un dossier à la main ».")
        if not ident:
            for _, d in self._tous():
                if d.get("contrat_id") == empreinte:
                    return {"id": d["id"], "nom": d["nom"], "deja": True}
        cree = not ident or ident == "nouveau"
        if cree:
            if not infos:
                return {"a_completer": {**lu["infos"], "document": lu["code"]}}
            ident = self.enregistrer({**lu["infos"], **infos, "id": None})["id"]
        chemin, d = self._trouver(ident)
        p = next((p for p in d["pieces"] if p["code"] == lu["code"]), None)
        if p is None and not cree:
            raise Refus(422, "Ce contrat de location ne va pas dans ce dossier : l'assuré y est indiqué comme propriétaire.")
        fichier = self._ranger(chemin, donnees, nom)
        if p:  # sinon (bail, mais l'expert a choisi « propriétaire »), le fichier reste dans le dossier
            self._recevoir(d, lu["code"], fichier)
            p["statut"] = "validee"  # déposé par l'expert lui-même
            p["fichiers"][-1].setdefault("origine", origine_ia.examiner(chemin / "pieces" / fichier, lu["texte"]))
        d["contrat_id"] = empreinte
        self._noter(d, "piece", "Contrat de location ajouté" if lu["code"] == "bail" else "Contrat d'assurance ajouté", [], [fichier])
        self._ecrire(chemin, d)
        return {"id": ident, "nom": d["nom"], "cree": cree, "contrat": True}

    @staticmethod
    def _justifies(d: dict) -> int:
        return len({b for j in d["justificatifs"] for b in j.get("biens", [])} & {b["id"] for b in d.get("biens", [])})

    def importer(self, donnees: bytes, nom: str, ident: str, complet: bool = False, infos: dict | None = None) -> dict:
        """PDF préparé par l'assuré avec « Mes factures ». ident : dossier choisi, « nouveau », ou vide (à retrouver).
        infos : ce que l'expert a saisi pour un nouveau dossier ; sans elles, rien n'est créé (« a_completer »).
        complet : envoi direct depuis « Mes factures », qui contient toujours tout le dossier (ce que l'assuré a retiré disparaît)."""
        fiche = lire_fiche(donnees)
        if fiche is None:
            return self.importer_inventaire(donnees, nom, ident, infos)
        tous = self._tous()
        if not ident:
            candidats = [d for _, d in tous if fiche["numero"] and _cle(d["numero"]) == _cle(fiche["numero"])]
            if not candidats and fiche["nom"]:
                candidats = [d for _, d in tous if _cle_nom(d["nom"]) == _cle_nom(fiche["nom"])
                             and not (fiche["numero"] and d["numero"])]  # même nom mais autre numéro : autre sinistre
            if len(candidats) != 1:
                return {"choix": {"nom": fiche["nom"], "numero": fiche["numero"], "nb": len(fiche["justificatifs"])}}
            ident = candidats[0]["id"]
        if ident == "nouveau":
            connu = {k: fiche[k] for k in ("nom", "numero", "date_sinistre")}
            if not infos:
                return {"a_completer": connu}
            ident = self.enregistrer({**connu, **infos, "id": None})["id"]
        chemin, d = self._trouver(ident)
        for k in ("numero", "date_sinistre"):
            d[k] = d[k] or fiche[k]
        connus = {j["id"]: j for j in d["justificatifs"]}
        nouveaux = [j for j in fiche["justificatifs"] if j["id"] not in connus]
        nom_de = lambda j: j["objet"] or j["nature"]  # noqa: E731
        details = [f"Ajouté : {nom_de(j)}" + ("" if j["montant"] is None else f", {_euros(j['montant'])}") for j in nouveaux]
        for j in fiche["justificatifs"]:
            if j["id"] in connus:
                a = connus[j["id"]]
                if a["montant"] != j["montant"]:
                    details.append(f"Montant corrigé pour {nom_de(j)} : {_euros(a['montant'])} → {_euros(j['montant'])}")
                if a["objet"] != j["objet"]:
                    details.append(f"Objet corrigé : {nom_de(a)} → {nom_de(j)}")
                connus[j["id"]].update(j)  # objet ou montant corrigé par l'assuré
            else:
                d["justificatifs"].append({**j, "recu_le": maintenant()})
        if complet:
            gardes = {j["id"] for j in fiche["justificatifs"]}
            details += [f"Retiré : {nom_de(j)}" for j in d["justificatifs"] if j["id"] not in gardes]
            d["justificatifs"] = [j for j in d["justificatifs"] if j["id"] in gardes]
        if d.get("biens"):
            d["inventaire"]["justifies"] = self._justifies(d)
        elif fiche["inventaire"]:
            d["inventaire"] = {**fiche["inventaire"], "recu_le": maintenant()}
        photos = [j for j in nouveaux if j["nature"].startswith("Photo")]
        piece_photos = any(p["code"] == "photos" for p in d["pieces"])
        deux = separer_envoi(donnees) if piece_photos else None
        pages = pages_par_ligne(donnees)
        recus, ranges = [], []
        if len(nouveaux) > len(photos) or photos and not piece_photos:
            recus.append(("justificatifs", *((deux[0], "Factures.pdf") if deux else (donnees, nom))))
        if photos and piece_photos:
            recus.append(("photos", *((deux[1], "Photos.pdf") if deux else (donnees, nom))))
        for code, octets, titre in recus:
            for p in d["pieces"]:
                if complet and p["code"] == code:  # le nouvel envoi reprend tout : il remplace le précédent dans la liste
                    p["fichiers"] = [f for f in p["fichiers"] if (f.get("origine") or {}).get("niveau") != "lignes"]
            ranges.append(self._ranger(chemin, octets, titre))
            self._recevoir(d, code, ranges[-1])
            choix = deux[2 if octets is deux[0] else 3] if deux else None  # place des pages dans le PDF séparé
            self._situer(d, {i: l if choix is None else [choix.index(n) for n in l] for i, l in pages.items()
                             if choix is None or set(l) <= set(choix)}, ranges[-1])
        manquent = {j["id"] for j in d["justificatifs"] if not j.get("pages")} & set(pages)
        if manquent:  # justificatif déjà connu, mais dont les pages n'avaient pas été retrouvées
            self._situer(d, {i: pages[i] for i in manquent}, self._ranger(chemin, donnees, nom))
        quoi = (f"{len(nouveaux)} nouveau{'x' if len(nouveaux) > 1 else ''} justificatif{'s' if len(nouveaux) > 1 else ''}"
                if nouveaux else "liste mise à jour" if details else "rien de nouveau")
        self._noter(d, "reception", f"Envoi de l'assuré : {quoi}", details, ranges)
        self._ecrire(chemin, d)
        return {"id": ident, "nom": d["nom"], "nouveaux": len(nouveaux)}

    @staticmethod
    def _situer(d: dict, pages: dict[str, list[int]], fichier: str) -> bool:
        """Retient où se trouve chaque justificatif, pour n'en montrer que les pages."""
        lignes = [j for j in d["justificatifs"] if pages.get(j["id"])]
        for j in lignes:
            j.update(fichier=fichier, pages=pages[j["id"]])
        return bool(lignes)

    def pdf_justificatif(self, ident: str, ligne: str) -> bytes | None:
        with contextlib.suppress(Refus):
            _, d = self._trouver(ident)
            j = next((j for j in d["justificatifs"] if j["id"] == ligne and j.get("pages")), None)
            f = self.fichier(ident, j["fichier"]) if j else None
            return extraire_pages(f, j["pages"]) if f else None
        return None

    def situer_anciens(self) -> None:
        """Envois reçus avant l'affichage ligne par ligne : les pages sont retrouvées une fois, en arrière-plan."""
        for _, d in self._tous():
            with self._verrou, contextlib.suppress(Refus, OSError):
                chemin, d = self._trouver(d["id"])
                change = False
                for f in sorted((chemin / "pieces").glob("*.pdf"), key=lambda f: f.stat().st_mtime, reverse=True):
                    manquent = [j for j in d["justificatifs"] if not j.get("pages")]
                    if not manquent:
                        break
                    trouvees = pages_par_ligne(f.read_bytes(), d["justificatifs"])
                    change |= self._situer(d, {j["id"]: trouvees.get(j["id"]) for j in manquent}, f.name)
                if change:
                    self._ecrire(chemin, d)

    def fichier(self, ident: str, nom: str) -> Path | None:
        try:
            chemin, _ = self._trouver(ident)
        except Refus:
            return None
        base = (chemin / "pieces").resolve()
        f = (base / nom).resolve()
        return f if f.parent == base and f.is_file() and f.suffix.lower() in (".pdf", ".jpg", ".png") else None

    # -- exemples --------------------------------------------------------------------
    def exemples(self, corps: dict) -> dict:
        for chemin, d in self._tous():
            if d.get("exemple") and not vers_corbeille(chemin):
                raise Refus(500, "Les exemples n'ont pas pu être mis à la Corbeille.")
        if corps.get("ajouter"):
            from exemples_expert import creer_exemples
            creer_exemples(self)
        return {}

    def separer_anciens(self) -> None:
        """Envois reçus avant la séparation : le même PDF était rangé dans les factures et dans les photos."""
        for _, d in self._tous():
            with self._verrou, contextlib.suppress(Refus, OSError):
                chemin, d = self._trouver(d["id"])
                if not any(p["code"] == "photos" for p in d["pieces"]):
                    continue
                change = False
                for p in d["pieces"]:
                    partie = {"justificatifs": 0, "photos": 1}.get(p["code"])
                    for f in p["fichiers"] if partie is not None else ():
                        fichier = chemin / "pieces" / Path(f["nom"]).name
                        deux = separer_envoi(fichier.read_bytes()) if fichier.suffix == ".pdf" and fichier.is_file() else None
                        if deux:
                            f.update(nom=self._ranger(chemin, deux[partie], ("Factures.pdf", "Photos.pdf")[partie]), origine={"niveau": "lignes"})
                            change = True
                if change:  # le PDF d'origine reste dans le dossier « pieces »
                    self._ecrire(chemin, d)

    def examiner_anciennes(self) -> None:
        """Pièces reçues avant l'ajout de l'indication sur l'origine : elles sont examinées une fois, en arrière-plan."""
        self.separer_anciens()
        self.situer_anciens()
        for chemin, d in self._tous():
            trouves = {}
            for f in {f["nom"] for p in d["pieces"] if p["code"] != "inventaire" for f in p["fichiers"] if "origine" not in f}:
                with contextlib.suppress(Exception):
                    trouves[f] = examiner_origine(chemin / "pieces" / Path(f).name)
            if not trouves:
                continue
            with self._verrou, contextlib.suppress(Refus, OSError):
                chemin, d = self._trouver(d["id"])  # le dossier a pu changer entre-temps
                for f in (f for p in d["pieces"] for f in p["fichiers"] if "origine" not in f and f["nom"] in trouves):
                    f["origine"] = trouves[f["nom"]]
                self._ecrire(chemin, d)

    # -- démarrage -------------------------------------------------------------------
    def quitter(self, corps: dict | None = None) -> dict:
        if self._serveur:
            threading.Thread(target=self._serveur.shutdown, daemon=True).start()
        return {}

    def lancer(self, ouvrir: bool = True, ports=PORTS) -> None:
        gestionnaire = type("GestionnaireExpert", (_GestionnaireExpert,), {"tdb": self})
        for port in ports:
            try:
                self._serveur = _Serveur(("127.0.0.1", port), gestionnaire)
                break
            except OSError:
                continue
        if self._serveur is None:
            sys.exit("Aucun port disponible pour ouvrir l'espace expert.")
        self.port = self._serveur.server_address[1]
        try:
            if json.loads((self.racine / "reglages.json").read_text(encoding="utf-8")).get("reseau"):
                self.ouvrir_reseau()
        except (OSError, ValueError, Refus):
            pass  # pas de Wi-Fi : l'expert verra la case décochée
        url = f"http://127.0.0.1:{self.port}/"
        print(f"Espace expert : {url}", flush=True)
        if ouvrir:
            webbrowser.open(url)

        def surveiller():
            while True:
                time.sleep(60)
                if time.monotonic() - self._derniere > 10 * 3600:
                    return self._serveur.shutdown()
        threading.Thread(target=surveiller, daemon=True).start()
        threading.Thread(target=self.examiner_anciennes, daemon=True).start()
        try:
            self._serveur.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.fermer_reseau()
            self._serveur.server_close()


class Refus(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def construire_page(donnees: dict, jeton: str) -> str:
    """Le logo est repris de la page « Mes factures » : un seul endroit à changer."""
    sinistre = (ICI / "modele_tableau_de_bord.html").read_text(encoding="utf-8")
    logo = re.search(r'\.logo\{background-image:url\("(data:image/[^"]+)"', sinistre)
    icone = re.search(r'<link rel="icon"[^>]*href="(data:image/[^"]+)"', sinistre)
    js = json.dumps(donnees, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    page = (ICI / "modele_expert.html").read_text(encoding="utf-8")
    return (page.replace("__LOGO__", logo.group(1) if logo else "").replace("__ICONE__", icone.group(1) if icone else "")
            .replace('"__JETON__"', json.dumps(jeton)).replace("/*__DONNEES__*/null", js))


class _GestionnaireExpert(_Gestionnaire):
    tdb: EspaceExpert

    # -- échanges avec « Mes factures » : la clé du dossier tient lieu d'autorisation ------------
    def _lien(self, corps: bytes | None = None) -> None:
        url = urlparse(self.path)
        morceaux = url.path.split("/")  # ["", "lien", clé, action]
        cle, action = (morceaux + ["", ""])[2:4]
        try:
            with self.tdb._verrou:
                if corps is not None:
                    if action == "relier":
                        return self._json(200, self.tdb.relier(cle))
                    if action not in ("piece", "dossier"):
                        raise Refus(404, "Route inconnue.")
                    if not corps:
                        raise Refus(400, "Le fichier est vide.")
                    code = parse_qs(url.query).get("code", [""])[0]
                    return self._json(200, self.tdb.recevoir_assure(cle, action, corps, unquote(self.headers.get("X-Nom-Fichier", "")), code))
                chemin, d = self.tdb.par_cle(cle)
                if action == "etat":
                    return self._json(200, self.tdb.vue_assure(d))
                if action == "inventaire" and d.get("inventaire_pdf"):
                    return self._envoyer_octets(200, (chemin / "pieces" / d["inventaire_pdf"]).read_bytes(), "application/pdf")
                raise Refus(404, "Route inconnue.")
        except Refus as e:
            return self._json(e.code, {"erreur": str(e)})
        except OSError:
            return self._json(500, {"erreur": "Le document n'a pas pu être enregistré par l'espace expert."})

    def do_HEAD(self):
        self.send_error(405)

    def do_GET(self):
        self.tdb.activite()
        url = urlparse(self.path)
        if url.path.startswith("/lien/"):
            return self._lien()
        if self.distant:  # par le Wi-Fi, rien d'autre que les échanges avec « Mes factures »
            return self.send_error(404)
        if not self._hote_ok():
            return self.send_error(403)
        if url.path == "/api/ping":
            return self._json(200, {"app": APP_ID, "version": VERSION})
        if url.path == "/" and not a_jour():
            return self._envoyer_octets(200, PAGE_MISE_A_JOUR.encode(), "text/html; charset=utf-8")
        if url.path == "/":
            return self._envoyer_octets(200, construire_page(self.tdb.donnees(), self.tdb.jeton).encode("utf-8"),
                                        "text/html; charset=utf-8", {"X-Frame-Options": "DENY"})
        if url.path == "/fichier":
            q = parse_qs(url.query)
            f = self.tdb.fichier(q.get("id", [""])[0], q.get("nom", [""])[0])
            if f is None:
                return self.send_error(404)
            return self._envoyer_octets(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        if url.path == "/justificatif":
            q = parse_qs(url.query)
            pdf = self.tdb.pdf_justificatif(q.get("id", [""])[0], q.get("ligne", [""])[0])
            return self.send_error(404) if pdf is None else self._envoyer_octets(200, pdf, "application/pdf")
        if url.path == "/rapport":
            pdf = self.tdb.pdf_rapport(parse_qs(url.query).get("id", [""])[0])
            return self.send_error(404) if pdf is None else self._envoyer_octets(200, pdf, "application/pdf")
        if url.path == "/api/donnees" and self._jeton_ok():
            return self._json(200, self.tdb.donnees())
        return self.send_error(404)

    def do_POST(self):
        self.tdb.activite()
        origine = self.headers.get("Origin")
        if urlparse(self.path).path.startswith("/lien/"):
            try:
                longueur = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                longueur = 0
            if longueur > LIMITE_FICHIER:
                self.close_connection = True
                return self._json(413, {"erreur": f"Ce fichier est trop lourd (maximum {LIMITE_FICHIER // 1048576} Mo)."})
            try:
                with self.tdb._verrou:
                    self.tdb.par_cle(urlparse(self.path).path.split("/")[2])  # clé vérifiée avant de lire le fichier
            except Refus as e:
                self._ignorer_corps()
                return self._json(e.code, {"erreur": str(e)})
            return self._lien(self.rfile.read(longueur) if longueur > 0 else b"")
        if urlparse(self.path).path == "/assure":
            # appelé par « Mes factures », jamais par un navigateur : une page web ne peut pas obtenir la clé
            if origine or self.headers.get("Sec-Fetch-Site") or not (self.distant or self._hote_ok()):
                self._ignorer_corps()
                return self._json(403, {"erreur": "Accès refusé."})
            try:
                corps = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 2000)) or b"{}")
                with self.tdb._verrou:
                    return self._json(200, self.tdb.connexion_assure(corps if isinstance(corps, dict) else {}, self.distant))
            except Refus as e:
                return self._json(e.code, {"erreur": str(e)})
            except ValueError:
                return self._json(400, {"erreur": "Requête invalide."})
            except OSError:
                return self._json(500, {"erreur": "Le dossier n'a pas pu être ouvert par l'espace expert."})
        if self.distant:
            self._ignorer_corps()
            return self.send_error(404)
        if not self._hote_ok() or not self._jeton_ok() or (origine and urlparse(origine).netloc not in self._origines()):
            self._ignorer_corps()
            return self._json(403, {"erreur": "Accès refusé. Rechargez la page."})
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            longueur = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            longueur = 0
        envoi = url.path in ("/api/joindre", "/api/importer")
        if longueur > (LIMITE_FICHIER if envoi else 1_000_000):
            self.close_connection = True
            return self._json(413, {"erreur": f"Ce fichier est trop lourd (maximum {LIMITE_FICHIER // 1048576} Mo)."})
        corps = self.rfile.read(longueur) if longueur > 0 else b""
        try:
            # le rapport prend le verrou lui-même : l'outil reste utilisable pendant que Gemini rédige
            with contextlib.nullcontext() if url.path == "/api/rapport/generer" else self.tdb._verrou:
                if envoi:
                    if not corps:
                        raise Refus(400, "Le fichier est vide.")
                    nom = unquote(self.headers.get("X-Nom-Fichier", ""))
                    infos = json.loads(unquote(self.headers.get("X-Dossier", "")) or "null")
                    if infos is not None and not isinstance(infos, dict):
                        raise ValueError
                    r = (self.tdb.joindre(corps, nom, q.get("id", ""), q.get("code", "")) if url.path == "/api/joindre"
                         else self.tdb.importer(corps, nom, q.get("id", ""), infos=infos))
                else:
                    actions = {"/api/dossier": self.tdb.enregistrer, "/api/piece": self.tdb.piece,
                               "/api/piece/ajouter": self.tdb.ajouter_piece, "/api/contact": self.tdb.contact,
                               "/api/clore": self.tdb.clore, "/api/acces": self.tdb.acces, "/api/supprimer": self.tdb.supprimer,
                               "/api/explorer": self.tdb.explorer, "/api/exemples": self.tdb.exemples,
                               "/api/rapport/generer": self.tdb.generer_rapport, "/api/rapport": self.tdb.enregistrer_rapport,
                               "/api/quitter": self.tdb.quitter}
                    if url.path not in actions:
                        raise Refus(404, "Route inconnue.")
                    objet = json.loads(corps or b"{}")
                    if not isinstance(objet, dict):
                        raise ValueError
                    r = actions[url.path](objet)
                return self._json(200, {"ok": True, **r, "donnees": self.tdb.donnees()})
        except Refus as e:
            return self._json(e.code, {"erreur": str(e)})
        except ValueError:
            return self._json(400, {"erreur": "Requête invalide."})
        except OSError as e:
            return self._json(500, {"erreur": f"Le fichier n'a pas pu être enregistré ({e.strerror})."})


def creer_raccourci(bureau: Path) -> Path:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    lien = bureau / "Espace expert.lnk"
    q = lambda v: str(v).replace("'", "''")  # noqa: E731
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(lien)}');"
                    f"$s.TargetPath='{q(pythonw if pythonw.exists() else sys.executable)}';"
                    f"$s.Arguments='\"{q(ICI / 'expert.py')}\"';$s.WorkingDirectory='{q(ICI)}';"
                    f"$s.Description='Suivi des dossiers après incendie';$s.IconLocation='{q(ICI / 'logo.ico')}';$s.Save()"],
                   check=True, capture_output=True)
    return lien


def main() -> None:
    from telecharger_factures import dossier_bureau
    parser = argparse.ArgumentParser(description="Suivi des dossiers après incendie pour l'expert.")
    parser.add_argument("--raccourci", action="store_true", help="crée l'icône « Espace expert » sur le Bureau")
    parser.add_argument("--dossier", type=Path, default=None, help=f"emplacement des dossiers (défaut : Bureau\\{NOM_RACINE})")
    args = parser.parse_args()
    if args.raccourci:
        print(f"Raccourci créé : {creer_raccourci(dossier_bureau())}")
    elif deja_ouvert(PORTS[0], APP_ID):
        webbrowser.open(f"http://127.0.0.1:{PORTS[0]}/")
    else:
        try:
            cle = FICHIER_CLE.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            cle = ""
        EspaceExpert(args.dossier or dossier_bureau() / NOM_RACINE, cle or os.environ.get("GEMINI_API_KEY", "").strip(), FICHIER_CLE).lancer()


if __name__ == "__main__":
    main()
