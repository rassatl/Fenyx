"""
Lecture d'un contrat d'habitation (assurance ou location) : ce qui permet de préremplir un dossier.

Les contrats n'ont pas de modèle commun : seules les informations trouvées sans ambiguïté sont reprises, le reste
est laissé vide, et l'expert vérifie tout avant de créer le dossier. Rien ne sort de l'ordinateur.
"""
from __future__ import annotations

import re
import tempfile
import unicodedata
from pathlib import Path

import ia_documents

SCORE_SUR = 6  # « conditions particulières », ou plusieurs indices : un long contrat parle aussi de sinistre, de bail, de prêt…
CIVILITE = r"(?:m\.?|mr\.?|mme\.?|mlle\.?|monsieur|madame|mademoiselle)"
RE_CIVILITE = re.compile(rf"^{CIVILITE}(?:\s*(?:et|ou|&|/)\s*{CIVILITE})?\s+", re.I)
ASSUREURS = ["MAIF", "MACIF", "MAAF", "Matmut", "GMF", "MMA", "AXA", "Allianz", "Groupama", "Generali", "Pacifica", "Crédit Agricole Assurances",
             "BPCE Assurances", "Assurances du Crédit Mutuel", "Sogessur", "Abeille Assurances", "Aviva", "Direct Assurance", "Swiss Life",
             "SwissLife", "La Banque Postale Assurances", "BNP Paribas Cardif", "Cardif", "Thélem", "Mutuelle de Poitiers", "L'olivier Assurance",
             "Eurofil", "Ornikar", "Luko", "Lovys", "Leocare", "Acheel", "Areas", "SMACL", "Suravenir", "Gan Assurances"]
BOITES_PERSONNELLES = r"gmail|outlook|hotmail|live|yahoo|orange|wanadoo|free|sfr|laposte|icloud|bbox|numericable|proton(?:mail)?|gmx|msn"
VOIE = r"\b(?:rue|avenue|av|boulevard|bd|place|chemin|route|impasse|allee|quai|cours|square|residence|lotissement|hameau|lieu.?dit|passage|sentier|ruelle|faubourg|villa)\b"
CP = re.compile(r"\b\d{5}\s+[A-Za-zÀ-ÿ]")
# mots d'une étiquette ou d'une phrase, jamais d'un nom
PAS_UN_NOM = re.compile(r"\b(?:contrat|assur\w*|adresse|date|numero|conditions?|particulieres?|logement|habitation|locataire|proprietaire|bailleur|souscripteur|"
                        r"nom|prenoms?|societe|agence|client|garanties?|vous|votre|vos|nous|est|sont|personnes?|telephone|email|mail|risque|"
                        r"qualite|designation|preneur|ci|apres|denommee?|soussignee?s?|cotisation|page|societaire)\b")


def normaliser(v: str) -> str:
    """Minuscules sans accents, caractère pour caractère : une position trouvée ici vaut aussi dans le texte d'origine."""
    return "".join((unicodedata.normalize("NFKD", c).encode("ascii", "ignore").decode().lower() or " ")[0] for c in v)


def _propre(v: str) -> str:
    return re.sub(r"\s+", " ", v).strip(" \t:;,.-–—|*•")


def _nom(v: str) -> str:
    """Le nom contenu dans ce texte, ou rien si cela n'y ressemble pas."""
    v = _propre(re.split(r"\s{3,}|[,;(|]|\s[–—-]\s|\b(?:n[ée]+(?:\(e\))?\s+le|demeurant|domicili|ci-apr|adresse|date|t[ée]l)", v, flags=re.I)[0])
    sans = _propre(RE_CIVILITE.sub("", v + " "))
    nom = v if re.match(rf"{CIVILITE}\s*(?:et|ou|&|/)\s", v, re.I) else sans
    mots = sans.split()
    if not 1 <= len(mots) <= 5 or re.search(r"\d|@", sans) or not all(re.match(r"[A-Za-zÀ-ÿ]", m) for m in mots) or PAS_UN_NOM.search(normaliser(sans)):
        return ""
    return nom if any(m[0].isupper() for m in mots) else ""


def _apres(lignes: list[str], etiquette: str, lire, portee: int = 1):
    """Ce que « lire » trouve après une étiquette : sur la même ligne, sinon sur les suivantes."""
    motif = re.compile(rf"(?:^|.*?\b)(?:{etiquette})\s*(.*)$")
    for i, ligne in enumerate(lignes):
        m = motif.match(normaliser(ligne))
        if not m:
            continue
        reste = ligne[m.start(1):]
        if trouve := lire([reste, *lignes[i + 1:i + 1 + portee]] if _propre(reste) else lignes[i + 1:i + 1 + portee]):
            return trouve
    return ""


def _adresse(lignes: list[str]) -> str:
    """Adresse complète (jusqu'au code postal et à la ville) au début de ces lignes."""
    garde = []
    for ligne in lignes:
        ligne = _propre(ligne)
        if m := CP.search(ligne):
            fin = re.split(r"\s{3,}|[;|(]|\s[–—-]\s", ligne[m.start():])[0]
            debut = ligne[:m.start()]
            if garde or re.search(r"\d", debut) or re.search(VOIE, normaliser(debut)) or not _propre(debut):
                return _propre(", ".join([*garde, *([_propre(debut)] if _propre(debut) else []), _propre(fin)]))[:300]
            return ""
        if re.match(r"\d+\s*(?:bis|ter|quater|[a-d])?[\s,]", normaliser(ligne)) or re.search(VOIE, normaliser(ligne)) or re.match(r"(?:appartement|appt?|bat|batiment|etage|residence)\b", normaliser(ligne)):
            garde.append(ligne)
        elif garde:
            return ""  # l'adresse s'arrête sans ville : rien de sûr
    return ""


def _statut(t: str) -> str:
    """« locataire » ou « proprietaire » quand le contrat le dit de la personne assurée."""
    for motif in (r"(?:qualite|statut|occupation|situation|vous etes|en tant que|occupant|assuree? est)[^.\n]{0,40}?\b(non |co)?(locataire|proprietaire)",
                  r"\b(non |co)?(locataire|proprietaire) (?:occupant|de (?:votre|son|ce|l'|la|cet)|du (?:logement|bien))"):
        trouves = {m.group(2) for m in re.finditer(motif, t) if m.group(1) != "non "}
        if len(trouves) == 1:
            return trouves.pop()
    presents = {m for m in ("locataire", "proprietaire") if re.search(rf"\b{m}\b", t)}
    return presents.pop() if len(presents) == 1 else ""


def extraire(texte: str, bail: bool = False) -> dict:
    """Informations du contrat ; une clé absente n'a pas été trouvée."""
    texte = texte.replace("\xa0", " ").replace("’", "'").replace("œ", "oe")
    lignes = [l.strip() for l in texte.splitlines() if l.strip()]
    t, r = normaliser("\n".join(lignes)), {}
    premier = lambda l: next((n for x in l if (n := _nom(x))), "")  # noqa: E731
    qui = r"locataires?|preneurs?" if bail else r"souscripteurs?|preneur d'assurance|nom de l'assuree?|assuree?s?|titulaire(?: du contrat)?|societaire"
    nom = _apres(lignes, rf"(?:{qui})(?:\(e?s?\))?(?:\s*(?:nom et prenoms?|principal))?\s*(?::|$)", premier)
    if not nom:
        seul = _apres(lignes, r"(?<!pre)(?<!de )nom(?: de famille)?\s*:", premier)
        prenom = _apres(lignes, r"prenoms?\s*:", premier)
        nom = (f"{prenom} {seul}" if prenom and seul and prenom not in seul else seul) or _apres(lignes, r"(?:nom et prenoms?|nom,? prenoms?|prenoms? et nom)\s*(?::|$)", premier)
    if not nom and not bail:  # bloc d'adresse d'un courrier : « Mme Claire DURAND »
        nom = next((n for l in lignes if RE_CIVILITE.match(l) and len((n := _nom(l)).split()) >= 2), "")
    if nom:
        r["nom"] = nom[:120]
    lieu = (r"adresse (?:du |de |des |de l')?(?:risque|logement|bien|habitation|lieux?)s?(?: assuree?s?| louee?s?)?|lieu (?:du risque|assure|d'assurance)|"
            r"situation du (?:risque|logement|bien)|(?:risque|logement|bien|habitation) (?:assuree?|louee?|situee?)(?: a| au)?|situee? (?:a|au)\b|localisation du (?:logement|bien)")
    adresse = _apres(lignes, rf"(?:{lieu})(?!\w)\s*:?", _adresse, 4)
    if not adresse and not bail and nom:  # à défaut, l'adresse écrite sous le nom
        i = next((i for i, l in enumerate(lignes) if nom in l), None)
        adresse = _adresse([x for x in lignes[i + 1:i + 5]]) if i is not None else ""
        adresse = adresse or _apres(lignes, r"adresse\s*:", _adresse, 3)
    if adresse:
        r["adresse"] = adresse
    if bail:
        r["occupation"] = "locataire"
    else:
        if statut := _statut(re.sub(r"\s+", " ", t)):
            r["occupation"] = statut
        ecrit = _apres(lignes, r"(?:assureur|compagnie(?: d'assurances?)?|societe d'assurances?)\s*:", lambda l: _propre(l[0])[:80] if l else "")
        nb = {a: len(re.findall(rf"(?<![\w.@-]){re.escape(normaliser(a))}(?!\w)", t)) for a in ASSUREURS}
        connu = max(nb, key=nb.get)
        if ecrit or nb[connu]:
            r["assureur"] = ecrit or connu
        if m := re.search(r"(?:contrat|police)(?: d'assurance| habitation)?\s*(?:n[o°.]*|numero)\s*:?\s*([a-z0-9][a-z0-9 ./-]{3,24})|"
                          r"\bn(?:umero|[o°.]*)\s*(?:de |du )?(?:contrat|police)\s*:?\s*([a-z0-9][a-z0-9 ./-]{3,24})", t):
            if n := re.match(r"(?:[a-z]{0,4}[ ./-]?\d[a-z0-9./-]*)(?: \d[\d./-]*)*", m.group(1) or m.group(2)):
                if len(re.findall(r"\d", n.group())) >= 4:
                    r["notes"] = f"Contrat d'assurance n° {n.group().strip(' ./-').upper()}"
    # les coordonnées de l'agence figurent aussi sur le contrat : seules une boîte personnelle et un mobile uniques sont repris
    boites = set(re.findall(rf"[\w.+-]+@(?:{BOITES_PERSONNELLES})\.(?:com|fr|net|me)\b", t))
    mobiles = {re.sub(r"\D", "", m) for m in re.findall(r"(?<!\d)0[67](?:[ .-]?\d{2}){4}(?!\d)", t)}
    if len(boites) == 1 and not bail:
        r["email"] = boites.pop()
    if len(mobiles) == 1 and not bail:
        r["telephone"] = " ".join(re.findall(r"\d\d", mobiles.pop()))
    return r


def lire(donnees: bytes) -> dict:
    """{"code": "contrat" ou "bail", "infos", "texte"}. Si ce n'est pas un contrat, « code » est vide ;
    « type » et « lisible » décrivent alors le document, pour le dire à l'expert."""
    ext = ".pdf" if donnees.startswith(b"%PDF") else ".png" if donnees.startswith(b"\x89PNG") else ".jpg"
    with tempfile.TemporaryDirectory() as tmp:
        fichier = Path(tmp) / f"contrat{ext}"
        fichier.write_bytes(donnees)
        try:
            texte, source = ia_documents.lire_texte(fichier)
        except Exception:  # fichier abîmé
            texte, source = "", "illisible"
    code, _, s = ia_documents.classer(texte, source)
    if code not in ("contrat", "bail") and s["contrat"] >= SCORE_SUR and "declaration de sinistre" not in normaliser(texte[:300]):
        code = "contrat"
    if code in ("contrat", "bail"):
        return {"code": code, "infos": extraire(texte, code == "bail"), "texte": texte}
    return {"code": "", "type": code, "lisible": len(texte.strip()) >= ia_documents.TEXTE_MINIMUM}
