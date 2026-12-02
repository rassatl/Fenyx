"""
Classement des factures en catégories (= sous-dossiers du dossier Factures).

Ordre de décision :
  1. une marque connue dans l'expéditeur (nom + adresse e-mail) ;
  2. une marque connue dans l'objet du mail ou le nom du PDF ;
  3. les mots-clés trouvés dans le contenu du PDF (la catégorie la plus citée) ;
  4. sinon « Autres ».

Pour corriger un classement, ajoute simplement la marque dans la bonne liste
ci-dessous (en minuscules, sans accents). Tu peux aussi déplacer un fichier à la
main dans un autre dossier : le tableau de bord suit l'arborescence réelle.
"""
from __future__ import annotations

import re
import unicodedata

AUTRES = "Autres"

# Photos et documents ajoutés à la main par le sinistré (depuis l'ordinateur ou le téléphone)
DOSSIER_AJOUTS = "Documents ajoutés"

# Rubriques mises en avant pour un dossier de sinistre (preuves de ce que l'on possédait)
UTILES_ASSURANCE = [DOSSIER_AJOUTS, "Achats d'objets", "Logement et travaux", "Assurances et banque"]

# Anciens noms de dossiers -> nouveaux (renommés automatiquement au lancement)
RENOMMAGES = {
    "Shopping": "Achats d'objets",
    "Logement": "Logement et travaux",
    "Banque & Assurances": "Assurances et banque",
    "Énergie & Eau": "Énergie et eau",
    "Télécom & Internet": "Téléphone et internet",
    "Transports & Voyages": "Transports et voyages",
    "Alimentation & Livraison": "Alimentation",
    "Abonnements & Logiciels": "Abonnements",
    "Études & Formation": "Études et formation",
    "Impôts & Administration": "Impôts et démarches",
    "Sport & Loisirs": "Sport et loisirs",
}

CATEGORIES: dict[str, dict[str, list[str]]] = {
    "Énergie et eau": {
        "marques": ["edf", "engie", "totalenergies", "total energies", "ekwateur", "vattenfall",
                    "mint energie", "ohm energie", "planete oui", "enercoop", "ilek", "eni", "sowee",
                    "gaz de bordeaux", "alterna", "veolia", "suez", "eau de paris", "saur", "enedis", "grdf",
                    "octopus energy", "happ e"],
        "contenu": ["kwh", "electricite", "gaz naturel", "point de livraison", "consommation d'eau",
                    "eau potable", "releve de compteur", "index de consommation"],
    },
    "Téléphone et internet": {
        "marques": ["free", "free mobile", "freebox", "free telecom", "orange", "sosh", "sfr", "red by sfr",
                    "bouygues", "bouygues telecom", "b&you", "la poste mobile", "prixtel", "nrj mobile",
                    "lebara", "lycamobile", "syma", "youprice", "coriolis", "cdiscount mobile", "auchan telecom"],
        "contenu": ["forfait mobile", "box internet", "fibre", "ligne fixe", "numero de ligne", "appels",
                    "sms", "4g", "5g", "internet"],
    },
    "Logement et travaux": {
        "marques": ["foncia", "nexity", "citya", "century 21", "orpi", "laforet", "guy hoquet", "crous",
                    "studapart", "action logement", "lodgis", "uniplaces", "spotahome", "studefi", "nexity studea",
                    "les estudines", "kley", "twenty campus", "student factory", "cardinal campus"],
        "contenu": ["loyer", "charges locatives", "quittance", "bail", "depot de garantie", "residence etudiante",
                    "logement", "travaux", "main d'oeuvre", "fourniture et pose", "intervention", "plomberie",
                    "menuiserie", "peinture", "carrelage", "toiture", "renovation"],
    },
    "Assurances et banque": {
        "marques": ["axa", "maif", "macif", "matmut", "allianz", "groupama", "gmf", "mma", "maaf", "generali",
                    "april", "luko", "lovys", "leocare", "hiscox", "direct assurance", "l'olivier assurance",
                    "credit agricole", "societe generale", "bnp", "bnp paribas", "lcl", "la banque postale",
                    "caisse d'epargne", "banque populaire", "credit mutuel", "cic", "boursorama", "boursobank",
                    "fortuneo", "hello bank", "ing", "revolut", "n26", "lydia", "sumeria", "nickel",
                    "orange bank", "monabanq", "shine", "qonto"],
        "contenu": ["assurance", "prime d'assurance", "contrat d'assurance", "cotisation", "frais bancaires",
                    "sinistre", "franchise", "assure"],
    },
    "Santé": {
        "marques": ["doctolib", "ameli", "assurance maladie", "cpam", "alan", "harmonie mutuelle", "mgen",
                    "malakoff humanis", "lmde", "heyme", "smerra", "cerballiance", "biogroup", "synlab",
                    "optical center", "krys", "afflelou", "atol", "general d'optique", "pharmacie", "mutuelle"],
        "contenu": ["consultation", "ordonnance", "feuille de soins", "medecin", "docteur", "pharmacie",
                    "mutuelle", "soins", "dentaire", "kinesitherapie", "laboratoire", "ophtalmologie"],
    },
    "Transports et voyages": {
        "marques": ["sncf", "sncf connect", "ouigo", "tgv", "trainline", "blablacar", "uber", "bolt", "free now",
                    "heetch", "g7", "lime", "dott", "tier", "voi", "cityscoot", "ratp", "ile-de-france mobilites",
                    "navigo", "astuce", "air france", "easyjet", "ryanair", "transavia", "vueling", "volotea",
                    "lufthansa", "flixbus", "getaround", "ada", "europcar", "hertz", "sixt", "vinci autoroutes",
                    "sanef", "aprr", "bip&go", "ulys", "indigo", "onepark", "zenpark", "booking", "booking com",
                    "airbnb", "accor", "ibis", "hotels com", "expedia", "opodo", "lastminute",
                    # réseaux de bus / tram
                    "vitalis", "tisseo", "ilevia", "transpole", "tbm", "twisto", "fil bleu", "star rennes",
                    "rtm", "lignes d'azur", "tag grenoble", "keolis", "transdev"],
        "contenu": ["trajet", "voyage", "billet", "passager", "carburant", "gazole", "sp95", "sp98", "peage",
                    "stationnement", "chauffeur", "location de vehicule", "nuitee", "hebergement", "hotel",
                    "aller retour", "embarquement"],
    },
    "Alimentation": {
        "marques": ["uber eats", "deliveroo", "just eat", "frichti", "flink", "carrefour", "e leclerc", "leclerc",
                    "auchan", "monoprix", "intermarche", "lidl", "aldi", "franprix", "picard", "super u",
                    "systeme u", "grand frais", "la belle vie", "too good to go", "hellofresh", "quitoque",
                    "mcdonald's", "burger king", "kfc", "domino's", "dominos"],
        "contenu": ["repas", "restaurant", "livraison de repas", "courses alimentaires", "boissons"],
    },
    "Achats d'objets": {
        "marques": ["amazon", "fnac", "darty", "boulanger", "cdiscount", "ldlc", "materiel net", "rue du commerce",
                    "back market", "backmarket", "apple store", "decathlon", "intersport", "go sport", "zalando",
                    "asos", "zara", "h&m", "uniqlo", "kiabi", "shein", "temu", "aliexpress", "vinted", "leboncoin",
                    "ikea", "leroy merlin", "castorama", "conforama", "maisons du monde", "sephora", "nocibe",
                    "yves rocher", "galeries lafayette", "veepee", "showroomprive", "rakuten", "ebay", "etsy",
                    "samsung", "dell", "lenovo", "nike", "adidas",
                    # informatique / high-tech
                    "steelseries", "corsair", "logitech", "razer", "hyperx", "kubii", "topachat", "grosbill",
                    "alternate", "infomax", "cybertek", "raspberry pi",
                    # électroménager, maison, bricolage
                    "electro depot", "ubaldi", "gifi", "la redoute", "brico depot", "bricomarche", "mr bricolage",
                    "alinea", "camif", "habitat", "but", "lapeyre", "darty pro",
                    # vêtements
                    "jules", "celio", "bershka", "pull&bear", "primark", "decathlon", "snipes", "courir"],
        "contenu": ["frais de port", "colis", "expedie", "retour produit", "garantie constructeur",
                    "quantite", "quantity", "qty", "shipping", "frais de livraison", "expedition"],
    },
    "Abonnements": {
        "marques": ["netflix", "spotify", "deezer", "disney+", "disney plus", "canal+", "canalplus", "mycanal",
                    "prime video", "amazon prime", "apple", "icloud", "app store", "google", "google one",
                    "google play", "youtube", "microsoft", "office 365", "microsoft 365", "xbox", "playstation",
                    "steam", "nintendo", "adobe", "openai", "chatgpt", "anthropic", "claude ai", "github",
                    "jetbrains", "notion", "dropbox", "canva", "ovh", "ovhcloud", "o2switch", "hostinger", "ionos",
                    "gandi", "amazon web services", "aws", "heroku", "vercel", "nordvpn", "proton", "duolingo",
                    "audible", "kindle", "molotov", "dazn", "bein", "crunchyroll", "twitch", "patreon", "linkedin",
                    "paddle", "le monde", "mediapart", "le figaro"],
        "contenu": ["abonnement mensuel", "abonnement annuel", "licence", "subscription", "renouvellement",
                    "premium", "stockage", "cloud"],
    },
    "Études et formation": {
        "marques": ["esigelec", "parcoursup", "cvec", "udemy", "coursera", "openclassrooms", "datacamp",
                    "codecademy", "ets global", "toeic", "toefl", "ornikar", "stych", "en voiture simone",
                    "lepermislibre", "code rousseau", "campus france", "ecole de conduite", "auto ecole",
                    "auto-ecole"],
        "contenu": ["frais de scolarite", "scolarite", "etudiant", "inscription", "formation", "examen",
                    "diplome", "semestre", "universite", "ecole"],
    },
    "Impôts et démarches": {
        "marques": ["impots gouv", "dgfip", "finances publiques", "ants", "antai", "urssaf", "caf", "prefecture",
                    "service-public", "service public", "tresor public", "france travail", "pole emploi", "mairie"],
        "contenu": ["impot", "taxe d'habitation", "taxe fonciere", "amende", "contravention", "avis d'imposition",
                    "cotisations sociales", "redevance"],
    },
    "Sport et loisirs": {
        "marques": ["basic-fit", "basic fit", "fitness park", "keep cool", "neoness", "l'orange bleue", "ucpa",
                    "pathe", "gaumont", "ugc", "cgr", "kinepolis", "fnac spectacles", "ticketmaster", "see tickets",
                    "weezevent", "billetreduc", "shotgun", "dice", "helloasso", "playtomic", "urban soccer",
                    "le five", "disneyland", "parc asterix", "parapente", "yurplan", "escalade"],
        "contenu": ["salle de sport", "fitness", "seance", "spectacle", "concert", "cinema", "adhesion",
                    "billet d'entree", "festival", "parapente", "bapteme", "escalade", "randonnee",
                    "forfait de ski", "plongee"],
    },
}

# Marques trop courtes ou trop courantes pour être cherchées ailleurs que dans l'expéditeur
AMBIGUES = {"free", "orange", "ing", "bolt", "lime", "tier", "voi", "dott", "ada", "alan", "april", "shine",
            "nickel", "proton", "notion", "dice", "caf", "ants", "apple", "google", "steam", "astuce",
            "booking", "indigo", "cic", "mma", "axa", "eni", "saur", "suez", "atol", "g7", "ugc", "cgr",
            "jules", "courir", "alternate", "rtm", "tbm", "star rennes", "escalade", "parapente", "but", "habitat"}


def preparer(texte: str) -> str:
    """Minuscules, sans accents, ponctuation remplacée par des espaces (sauf & + ')."""
    texte = unicodedata.normalize("NFKD", (texte or "").replace("’", "'"))
    texte = "".join(c for c in texte if not unicodedata.combining(c)).lower()
    texte = re.sub(r"[^a-z0-9&+']+", " ", texte)
    return f" {texte.strip()} "


def _regex(mots: list[str]) -> re.Pattern:
    mots = sorted({preparer(m).strip() for m in mots}, key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(m) for m in mots) + r")(?![a-z0-9])")


_MARQUES = {cat: _regex(r["marques"]) for cat, r in CATEGORIES.items()}
_MARQUES_SURES = {
    cat: _regex([m for m in r["marques"] if preparer(m).strip() not in AMBIGUES] or ["\x00"])
    for cat, r in CATEGORIES.items()
}
_CONTENU = {cat: _regex(r["contenu"]) for cat, r in CATEGORIES.items()}


def _marque_la_plus_longue(texte: str, regex_par_cat: dict[str, re.Pattern]) -> str | None:
    meilleure, longueur = None, 0
    for cat, regex in regex_par_cat.items():
        for m in regex.finditer(texte):
            if len(m.group(1)) > longueur:
                meilleure, longueur = cat, len(m.group(1))
    return meilleure


def categoriser(expediteur: str, sujet: str = "", nom_fichier: str = "", texte_pdf: str = "") -> str:
    cat = _marque_la_plus_longue(preparer(expediteur), _MARQUES)
    if cat:
        return cat
    cat = _marque_la_plus_longue(preparer(f"{sujet} {nom_fichier}"), _MARQUES_SURES)
    if cat:
        return cat
    contenu = preparer(f"{sujet} {texte_pdf[:6000]}")
    scores = {cat: len(regex.findall(contenu)) for cat, regex in _CONTENU.items()}
    cat, score = max(scores.items(), key=lambda kv: kv[1])
    return cat if score > 0 else AUTRES
