"""
Inventaire des biens mobiliers : lecture du PDF rempli (modèle MAIF) et rapprochement avec les factures.

1. `lire_inventaire()` relit le PDF ligne par ligne : pièce, type de bien, valeur déclarée, précisions ajoutées
   par l'assuré. Les totaux imprimés dans le document servent à vérifier que tout a été lu.
2. `objets_dans_facture()` cherche les objets vendus dans une facture. Pour éviter les fausses pistes, il ignore
   les mentions légales et les accessoires (« câble TV », « coque iPhone »), et ne retient les mots à double sens
   (« four », « lit », « table »…) que dans une facture d'achat en français.
3. `proposer()` relie les deux. Ce ne sont que des propositions : c'est toujours l'utilisateur qui décide.

Pour améliorer les propositions, ajouter un mot dans OBJETS (en minuscules, sans accents ni tirets).
"""
from __future__ import annotations

import ctypes
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

# ---------------------------------------------------------------------------
# Vocabulaire : identifiant -> (nom affiché, mots sûrs, mots à double sens, mots valables seulement dans l'inventaire)
# Les variantes sont séparées par « | ». Pluriels, tirets et espaces sont gérés tout seuls.
# « (?!…) » : sauf si suivi de… ; « (?<!…) » : sauf si précédé de…
# ---------------------------------------------------------------------------
OBJETS: dict[str, tuple[str, str, str, str]] = {
    # --- cuisine ---
    "cuisine": ("Meubles de cuisine", "cuisine (integree|equipee|amenagee|sur mesure)|meuble de cuisine|element de cuisine|plan de travail|credence", "", "elements separes"),
    "refrigerateur": ("Réfrigérateur", "refrigerateur|frigo|frigidaire|fridge|refrigerator|combine froid", "", ""),
    "congelateur": ("Congélateur", "(?<!refrigerateur )congelateur|freezer", "", ""),
    "lave_vaisselle": ("Lave-vaisselle", "lave vaisselle|dishwasher", "", ""),
    "four": ("Four", "mini four|four (encastrable|multifonction|pyrolyse|electrique|a gaz|catalyse|vapeur|pose libre|a pizza|chaleur tournante)", "four(?! a| micro)", ""),
    "micro_ondes": ("Micro-ondes", "micro onde|microwave", "", ""),
    "plaques": ("Plaques de cuisson", "plaque (de cuisson|a induction|induction|vitroceramique|gaz)|table (de cuisson|a induction|induction|vitroceramique|gaz)", "", ""),
    "cuisiniere": ("Cuisinière", "cuisiniere|piano de cuisson", "", ""),
    "hotte": ("Hotte", "hotte", "", ""),
    "cafetiere": ("Cafetière", "cafetiere|machine a cafe|machine (expresso|espresso)|(nespresso|dolce gusto|senseo|tassimo)(?! (capsule|dosette))|percolateur|expresso broyeur", "", ""),
    "bouilloire": ("Bouilloire", "bouilloire|kettle", "", ""),
    "robot_cuisine": ("Robot, mixeur", "robot (de cuisine|patissier|multifonction|cuiseur|menager)|batteur|mixeur|blender|thermomix|cookeo|monsieur cuisine|kitchenaid|extracteur de jus|centrifugeuse|hachoir", "", "(?<!aspirateur )robot(?! aspirateur)"),
    "raclette": ("Appareil à raclette, fondue, crêpes", "appareil a (raclette|fondue|crepe)|crepiere|service a fondue|raclette \\d+ personne|pierrade", "raclette|fondue", "a crepe"),
    "grille_pain": ("Grille-pain", "grille pain|toaster", "", ""),
    "gaufrier": ("Gaufrier", "gaufrier|croque monsieur", "", ""),
    "friteuse": ("Friteuse", "friteuse|air fryer", "", ""),
    "cave_vin": ("Cave à vin", "cave a vin|cave de (service|vieillissement)", "", ""),
    "vaisselle": ("Vaisselle", "(?<!lave )vaisselle (en|de)|service de table|service a (the|cafe|dessert)|verre a (vin|pied|eau|whisky)|flute a champagne|saladier|menagere \\d+ piece", "(?<!lave )vaisselle(?! main)|assiette|couvert", "verre|plats"),
    "casseroles": ("Casseroles, poêles", "casserole|poele a frire|sauteuse|fait tout|autocuiseur|cocotte|wok|batterie de cuisine|ustensile de cuisine", "poele(?! a bois| a granule)", "ustensile"),
    "linge_table": ("Linge de table", "nappe|set de table|serviette de table|torchon", "", "linge de table"),
    # --- salon, salle à manger, chambres ---
    "table": ("Table", "table (a manger|de cuisine|extensible|de repas|ronde|rectangulaire)|ensemble table", "(?<!de )table(?! (de|a|basse|en annexe|des|ci|gigogne))", ""),
    "chaise": ("Chaises", "", "chaise(?! (de bureau|de jardin|longue|haute|gamer))|tabouret", ""),
    "armoire": ("Armoire, rangement", "armoire|penderie|dressing", "placard", ""),
    "buffet": ("Buffet", "meuble tv|banc tv|vaisselier|bahut|enfilade", "buffet", ""),
    "commode": ("Commode", "", "commode", ""),
    "chevet": ("Table de chevet", "table de (chevet|nuit)|chevet", "", ""),
    "canape": ("Canapé", "canape (d angle|convertible|lit|fixe|\\d places|cuir|en tissu|relax)|clic clac|sofa|banquette lit", "canape", ""),
    "fauteuil": ("Fauteuil", "pouf", "fauteuil(?! (de bureau|gamer|gaming|roulant))", ""),
    "table_basse": ("Table basse", "table (basse|de salon|gigogne)|gueridon", "", ""),
    "console_meuble": ("Console (meuble)", "console (d entree|extensible|murale)", "", "consoles(?! et)"),
    "bibliotheque": ("Bibliothèque", "", "bibliotheque", ""),
    "livres": ("Livres", "isbn|bande dessinee|livre (broche|relie|de poche|jeunesse)|roman policier|manga", "", "livre"),
    "etagere": ("Étagères", "etagere|rayonnage|meuble de rangement|kallax", "", "rangement"),
    "tv": ("Télévision", "televiseur|television(?! image)|smart tv|android tv|(oled|qled|led|4k|uhd) tv|tv (led|oled|qled|4k|uhd|hd|lcd|samsung|lg|sony|tcl|philips|hisense|\\d\\d)", "tv(?! (a|orange|free|sfr|bouquet))", ""),
    "dvd": ("Lecteur DVD, Blu-ray", "lecteur (dvd|blu ray)|home cinema|magnetoscope", "", "cassette|film"),
    "hifi": ("Chaîne hi-fi, enceintes", "chaine (hi fi|stereo)|enceinte (bluetooth|connectee|portable|sans fil|colonne|de salon)|barre de son|soundbar|sonos|amplificateur|platine vinyle|tourne disque|subwoofer|haut parleur", "enceinte", "hi fi|multiroom"),
    "disques": ("CD, vinyles", "disque vinyle|vinyle \\d+ tours", "", "cd(?! rom)"),
    "radio": ("Radio", "poste de radio|radio (reveil|fm|dab|numerique)", "", "radio"),
    "reveil": ("Réveil", "radio reveil|reveil (connecte|lumiere|digital|matin)", "reveil", ""),
    "photo": ("Appareil photo, caméscope", "appareil photo|camescope|gopro|reflex|canon eos|nikon [dz] ?\\d+|objectif (canon|nikon|sony|sigma|tamron)|instax|polaroid", "", ""),
    "musique": ("Instrument de musique", "guitare|piano(?! (de )?cuisson)|synthetiseur|batterie (acoustique|electronique)|violon|saxophone|trompette|flute (traversiere|a bec)|ukulele|accordeon|instrument de musique", "", ""),
    "telephone_fixe": ("Téléphone fixe", "telephone (fixe|dect)|gigaset|repondeur", "", "poste fixe|fax"),
    "smartphone": ("Téléphone portable", "smartphone|iphone|galaxy (s|a|z|m|note) ?(flip|fold)? ?\\d+|google pixel|redmi|oneplus|fairphone|huawei p ?\\d+", "telephone (portable|mobile)(?! (0|33|n|:|du))", "telephone portable"),
    "tableaux": ("Tableaux, cadres", "tableau (sur toile|deco|mural|peint)|toile imprimee|lithographie|cadre photo|affiche encadree|peinture a l huile", "", "tableau|peinture|dessin"),
    "miroir": ("Miroir", "", "miroir", ""),
    "tapis": ("Tapis", "tapis (salon|de salon|berbere|persan|d orient|shaggy|laine)|tapisserie murale", "tapis(?! (de|a) )", "tapisserie"),
    "rideaux": ("Rideaux, stores", "voilage|double rideau|store (occultant|enrouleur|venitien|banne|bateau)", "rideau", "tenture|store"),
    "luminaires": ("Luminaires, lampes", "luminaire|lampadaire|plafonnier|lampe (de chevet|de bureau|a poser|sur pied)|applique murale|suspension luminaire|guirlande lumineuse", "lampe(?! (uv|torche))|lustre", "applique|eclairage"),
    "deco": ("Décoration", "objet deco|bibelot|vase|aquarium|horloge murale", "bougie|figurine", "decoration|deco|plante"),
    "coussins": ("Coussins, plaids", "coussin|plaid", "", ""),
    "literie": ("Lit, literie", "matelas(?! (gonflable|de camping|de sol))|sommier|cadre de lit|tete de lit|surmatelas|literie|lit (coffre|mezzanine|superpose|gigogne|bebe)", "lit(?! (et|double standard))", ""),
    "linge_maison": ("Linge de maison", "couette|parure de lit|drap (housse|plat|de bain)|oreiller|taie d oreiller|linge de (lit|maison)|serviette de (bain|toilette)|couverture (polaire|chauffante|en laine)|traversin", "drap", "(?<!lave )(?<!seche )linge(?! de table)|couverture|serviette"),
    "vetements": ("Vêtements", "t shirt|tee shirt|sweat shirt|hoodie|lingerie|sous vetement|pyjama|jean (slim|droit|regular|skinny|homme|femme)", "vetement(?! de (sport|ski))|pantalon|chemise|chemisier|robe|jupe|pull|veste|costume|chaussette", "effets personnel"),
    "manteaux": ("Manteaux", "doudoune|parka|anorak|trench", "manteau|blouson", ""),
    "chaussures": ("Chaussures", "sneaker|bottine|escarpin|mocassin", "chaussure(?! de ski)|basket|botte|sandale", ""),
    "vetements_sport": ("Vêtements de sport, de ski", "(combinaison|veste|pantalon|salopette|gant|masque) de ski|survetement|legging", "", "vetements? de sport|de ski"),
    "bagages": ("Bagages, sacs", "valise|sac de voyage|sac a dos|samsonite", "", "bagage|sac(?! de couchage)"),
    # --- chambres d'enfants, bureau ---
    "bureau": ("Bureau (meuble)", "bureau (d angle|enfant|en bois|assis debout|reglable|informatique|gamer|gaming)", "", "bureau|table (et chaise )?de bureau"),
    "siege_bureau": ("Chaise de bureau", "(chaise|fauteuil|siege) (de bureau|gamer|gaming|ergonomique)", "", "chaise de bureau"),
    "jouets": ("Jouets, jeux", "jouet|lego|playmobil|poupee|peluche|puzzle|jeu de (societe|construction)", "", "jeux d enfant"),
    "jeux_exterieur": ("Jeux d'extérieur", "toboggan|balancoire|trampoline|portique|bac a sable", "", "jeux d enfant"),
    "console": ("Console, jeux vidéo", "playstation(?! (plus|store|network))|ps ?[345]|xbox(?! (live|game pass))|nintendo switch|switch (oled|lite)|console (de jeu|ps|xbox|portable)|jeu video|manette|steam deck", "", "console et jeux|console ps"),
    "baladeur": ("Baladeur", "baladeur|lecteur mp ?3|ipod", "", ""),
    "scolaire": ("Fournitures scolaires", "fourniture scolaire|cartable|calculatrice (graphique|scientifique)", "", "equipement scolaire|fourniture"),
    "ordinateur": ("Ordinateur", "ordinateur|pc (portable|gamer|fixe|de bureau)|laptop|macbook|imac|mac mini|chromebook|thinkpad|ideapad|inspiron|optiplex|dell (latitude|xps|pro \\d+|vostro)|latitude \\d{4}|zenbook|vivobook|surface (pro|laptop|go)", "", ""),
    "composants": ("Composants d'ordinateur", "carte (mere|graphique)|processeur (intel|amd)|geforce|(rtx|gtx) ?\\d{3,4}|radeon rx|ryzen \\d|core i\\d|disque (ssd|dur interne)|ssd (nvme|m ?2|\\d+ ?(go|to))|memoire (ddr|vive)|ddr[45]|asus rog|rog strix|nzxt|boitier (pc|atx)|alimentation (atx|pc)|raspberry pi", "", ""),
    "imprimante": ("Imprimante, scanner", "imprimante|scanner (a plat|de document|canon|epson)", "", "scanner"),
    "tablette": ("Tablette", "ipad|galaxy tab|tablette (tactile|android|graphique|samsung|lenovo)", "", "tablette"),
    "ecran": ("Écran d'ordinateur", "ecran (pc|gaming|gamer|incurve|ordinateur|\\d\\d)|moniteur", "", "ecran"),
    "clavier": ("Clavier", "clavier(?! (arrangeur|maitre))", "", ""),
    "souris": ("Souris", "souris (sans fil|gamer|gaming|filaire|optique|bluetooth|logitech)", "souris", ""),
    "casque": ("Casque audio, écouteurs", "casque (audio|gamer|gaming|bluetooth|sans fil|micro|a reduction)|ecouteur|airpods|headset|headphone|arctis", "casque(?! (velo|moto|de ski|integral|jet))", ""),
    "cle_usb": ("Clé USB", "cle usb", "", ""),
    "nas": ("Serveur de stockage (NAS)", "synology|qnap|serveur nas|disque dur externe", "", "nas"),
    "logiciels": ("Logiciels", "microsoft office|office (20\\d\\d|famille)|licence windows|windows 1[01]|antivirus", "", "logiciel|cd rom"),
    "domotique": ("Domotique", "domotique|thermostat connecte|(ampoule|prise) connectee|philips hue", "", ""),
    "multiprise": ("Câbles, multiprises", "multiprise", "", ""),
    # --- salle de bains ---
    "seche_cheveux": ("Sèche-cheveux", "seche cheveu|lisseur|fer a (lisser|boucler)|boucleur|airwrap|supersonic", "", ""),
    "rasoir": ("Rasoir", "rasoir|epilateur|tondeuse (a )?(barbe|cheveu)", "", ""),
    "pese_personne": ("Pèse-personne", "pese personne|balance (connectee|impedancemetre)", "", ""),
    "parfum": ("Parfums, toilette", "parfum|eau de (toilette|parfum)|trousse de toilette", "", "produits de toilette"),
    # --- cellier, buanderie ---
    "lave_linge": ("Lave-linge", "lave linge|machine a laver|washing machine", "", ""),
    "seche_linge": ("Sèche-linge", "seche linge", "", ""),
    "aspirateur": ("Aspirateur", "aspirateur|roomba|dyson v\\d+|balai (vapeur|electrique)|nettoyeur vapeur", "", ""),
    "repassage": ("Repassage", "fer a repasser|centrale vapeur|table a repasser|defroisseur", "", ""),
    "etendoir": ("Étendoir", "etendoir|sechoir a linge", "", ""),
    "vins": ("Vins, alcools", "grand cru|caisse de vin|champagne brut|whisky|bouteille de vin", "", "alcool|vin(?! de)"),
    # --- garage, jardin, sport ---
    "etabli": ("Atelier", "etabli (pliant|en bois|de menuisier|d atelier|multifonction)|servante d atelier", "", "atelier"),
    "jardin": ("Mobilier de jardin, barbecue", "salon de jardin|mobilier (de jardin|outdoor|d exterieur)|barbecue|plancha|parasol|transat|(table|chaise) de jardin|bain de soleil|hamac|jardiniere", "", ""),
    "outillage": ("Outillage", "perceuse|visseuse|ponceuse|raboteuse|scie (sauteuse|circulaire|a onglet)|meuleuse|perforateur|boite a outil|coffret (d outil|de vissage)|makita|escabeau|compresseur d air", "", "outillage"),
    "tondeuse": ("Tondeuse, débroussailleuse", "tondeuse (a gazon|thermique|robot|electrique gazon)|robot tondeuse|debroussailleuse|tronconneuse|taille haie|souffleur de feuille", "", "tondeuse"),
    "outils_jardin": ("Outils de jardin", "beche|rateau|secateur|brouette|arrosoir|tuyau d arrosage|outils? de jardin", "", "tuyau"),
    "nettoyeur": ("Nettoyeur haute pression", "nettoyeur haute pression|karcher", "", "nettoyeur"),
    "camping": ("Matériel de camping", "tente (de camping|\\d places|\\d personne|igloo)|sac de couchage|duvet|rechaud|matelas (gonflable|de camping|autogonflant)|materiel de camping", "", ""),
    "velo": ("Vélo", "velo (electrique|de ville|de route|enfant|gravel|pliant|tout)|vtt|vtc|bicyclette", "velo(?! d appartement)", ""),
    "trottinette": ("Trottinette", "trottinette", "", ""),
    "raquettes": ("Raquettes", "raquette", "", ""),
    "rollers": ("Rollers, skate", "roller|skateboard|longboard", "", ""),
    "ski": ("Skis", "ski (alpin|de fond|de randonnee)|chaussure de ski|snowboard|paire de ski", "", "ski"),
    "nautique": ("Sports nautiques", "planche a voile|planche de surf|stand up paddle|paddle gonflable|kitesurf|canoe|kayak|combinaison neoprene", "", ""),
    "golf": ("Matériel de golf", "club de golf|sac de golf|serie de fer", "", "golf"),
    "fitness": ("Musculation, fitness", "rameur|banc de musculation|haltere|tapis de course|velo d appartement|velo elliptique", "", "banc"),
    # --- objets précieux ---
    "bijoux": ("Bijoux", "(bague|collier|bracelet|alliance|pendentif) (en )?(or|argent|diamant)|boucle d oreille|joaillerie|bijouterie|or 18 carat", "bijou|bague|pendentif", ""),
    "montres": ("Montres", "rolex|tag heuer|montre (homme|femme|automatique|connectee|de luxe|quartz)|apple watch", "", "montre"),
    "argenterie": ("Argenterie", "argenterie|argent massif|christofle", "", ""),
    "art": ("Œuvres et meubles d'art", "sculpture|oeuvre d art|objet d art|antiquite|commissaire priseur|meuble (ancien|d epoque)", "", "meubles et objets d art"),
}
# Un mot de l'inventaire peut en désigner plusieurs
ASSOCIES = {"ordinateur": ["composants"]}
GROUPES = {
    "petit electromenager": ["cafetiere", "bouilloire", "robot_cuisine", "raclette", "grille_pain", "gaufrier", "friteuse", "micro_ondes"],
    "gros electromenager": ["refrigerateur", "congelateur", "lave_vaisselle", "four", "plaques", "cuisiniere", "hotte", "lave_linge", "seche_linge"],
}

# Rubriques où l'on ne cherche jamais d'objet, et rubriques où les mots à double sens sont acceptés
RUBRIQUES_EXCLUES = {"Transports et voyages", "Assurances et banque", "Énergie et eau", "Santé", "Impôts et démarches"}
RUBRIQUES_OBJETS = {"Documents ajoutés", "Achats d'objets", "Logement et travaux", "Sport et loisirs", "Autres", ""}

# Juste avant le mot, ils indiquent un accessoire ou un service, pas l'objet lui-même
_ACCESSOIRES = re.compile(
    r"(?:^| )(?:housse|coque|etui|support|cable|cordon|filtre|sacoche|piece|joint|ampoule|telecommande|fixation|cloche|"
    r"couvercle|adaptateur|chargeur|batterie|protection|protege|film|verre trempe|garantie|extension|assurance|installation|"
    r"mise en service|reparation|nettoyant|detartrant|cartouche|toner|pour|for|compatible|reprise|enlevement|meuble|banc|pied|"
    r"capsule|dosette|location|tapis|sac|abonnement|box)s?(?: [a-z0-9]+){0,2} ?$")
# Mentions légales : les objets qui y sont cités ne sont pas ceux de la facture
_LEGAL = re.compile(
    r"conditions generales|garantie legale|code (de la consommation|civil|de commerce)|retractation|penalite|indemnite|"
    r"recouvrement|copie privee|dechet|recycl|donnees personnelles|rgpd|mediat(eur|ion)|siret|\brcs\b|capital social|"
    r"\d go\b.*(superieure|inferieure|jusqu a)|(superieure|inferieure).*\d go\b|jusqu a \d+ ?go|vices? caches?|"
    r"defaut de conformite|reclamation|\barticles? [lrd] ?\d{3}|service apres vente|protection des donnees")
_FRANCAIS = re.compile(r"\b(facture|tva|ttc|ticket de caisse|montant|quantite|designation)\b")
_MOTS_VIDES = {"autres", "autre", "divers", "contenu", "accessoires", "petits", "petit", "elements", "equipement", "materiel", "mobilier",
               "objets", "meubles", "meuble", "cartons", "chambre", "chambres", "salle", "salon", "terrasse", "maison", "ancienne", "famille",
               "pieces", "reserve", "collection", "collections", "produits", "surgeles", "alimentaires", "reserves", "parking", "design",
               "mesure", "integre", "integres", "electrique", "connecte", "numerique", "personnels", "massif", "manger", "appareils", "postes", "jeux", "films"}


def mots(texte: str) -> str:
    """Minuscules, sans accents, ponctuation remplacée par des espaces : « Micro-ondes » -> « micro ondes »."""
    texte = unicodedata.normalize("NFKD", (texte or "").replace("œ", "oe").replace("Œ", "oe"))
    texte = "".join(c for c in texte if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", texte).strip()


def _motif(variantes: str) -> re.Pattern | None:
    """« lave linge|micro onde » -> expression qui accepte pluriels, mots collés et mots séparés."""
    if not variantes:
        return None
    # découpe sur les « | » qui ne sont pas entre parenthèses
    parties, niveau, courant = [], 0, ""
    for c in variantes:
        niveau += (c == "(") - (c == ")")
        if c == "|" and niveau == 0:
            parties.append(courant)
            courant = ""
        else:
            courant += c
    parties.append(courant)

    def pluriel(m: re.Match) -> str:
        mot = m.group(0)
        return mot if len(mot) < 3 or mot[-1] in "sxz" else mot + "[sx]?"

    sorties = []
    for p in parties:
        avant = re.match(r"(?:\(\?<![^)]*\))+", p)  # (?<!…) reste tel quel
        corps = p[avant.end():] if avant else p
        morceaux = re.split(r"(\(\?![^)]*(?:\([^)]*\)[^)]*)*\))", corps)
        corps = "".join(x if x.startswith("(?!") else re.sub(r" (?!\?)", " ?", re.sub(r"(?<!\\)\b[a-z]+\b", pluriel, x))
                        for x in morceaux)
        sorties.append((avant.group(0) if avant else "") + corps)
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(sorties) + r")(?![a-z0-9])")


@lru_cache(maxsize=None)
def _vocabulaire() -> list[tuple[str, re.Pattern | None, re.Pattern | None, re.Pattern]]:
    resultat = []
    for cle, (_, surs, doubles, inventaire) in OBJETS.items():
        resultat.append((cle, _motif(surs), _motif(doubles), _motif("|".join(x for x in (surs, doubles, inventaire) if x))))
    return resultat


def nom_objet(cle: str) -> str:
    return OBJETS[cle][0] if cle in OBJETS else cle.removeprefix("mot:").capitalize()


# ---------------------------------------------------------------------------
# Lecture du PDF rempli
# ---------------------------------------------------------------------------
def _segments(page) -> list[dict]:
    """Morceaux de texte horizontaux d'une page, avec leur position (les textes pivotés sont ignorés)."""
    tp = page.get_textpage()
    x, y = ctypes.c_double(), ctypes.c_double()
    segments, courant = [], None
    for i in range(tp.count_chars()):
        c = chr(pdfium_c.FPDFText_GetUnicode(tp.raw, i))
        if c in "\r\n\0￾":
            courant = None
            continue
        if c.isspace():
            if courant:
                courant["texte"] += " "
            continue
        if abs(pdfium_c.FPDFText_GetCharAngle(tp.raw, i)) > 0.1:
            courant = None
            continue
        pdfium_c.FPDFText_GetCharOrigin(tp.raw, i, ctypes.byref(x), ctypes.byref(y))
        gauche, _, droite, _ = tp.get_charbox(i)
        if courant and abs(courant["y"] - y.value) < 0.7 and -3 < gauche - courant["x1"] < 9:
            courant["texte"] += c
            courant["x1"] = max(courant["x1"], droite)
        else:
            courant = {"y": y.value, "x0": gauche, "x1": droite, "texte": c}
            segments.append(courant)
    for s in segments:
        s["texte"] = re.sub(r"\s+", " ", re.sub(r"\.{4,}", " ", s["texte"])).strip()
    return [s for s in segments if s["texte"]]


_VALEUR = re.compile(r"^\d[\d ]*(?:[.,]\d{1,2})? ?€$")


def _nombre(texte: str) -> float:
    return float(re.sub(r"[^\d,.]", "", texte).replace(",", "."))


def _lignes(page) -> list[dict]:
    """Lignes du tableau : libellé, précision manuscrite, valeur, présence d'une puce."""
    largeur = page.get_size()[0]
    segments = _segments(page)
    lignes: list[dict] = []
    for s in sorted((s for s in segments if s["x0"] < largeur * 0.2 and s["texte"] != "•"
                     and not s["texte"].startswith("(") and not _VALEUR.match(s["texte"])),
                    key=lambda s: -s["y"]):
        puce = s["texte"].startswith("•")
        lignes.append({"y": s["y"], "libelle": s["texte"].lstrip("• ").strip(), "precision": "", "valeur": None, "puce": puce})
    if not lignes:
        return []

    def proche(s, ecart=4.2):
        l = min(lignes, key=lambda l: abs(l["y"] - s["y"]))
        return l if abs(l["y"] - s["y"]) <= ecart else None

    for s in segments:
        if s["texte"] == "•":
            if l := proche(s):
                l["puce"] = True
        elif _VALEUR.match(s["texte"]) and s["x1"] > largeur * 0.8:
            if l := proche(s):
                l["valeur"] = _nombre(s["texte"])
        elif s["texte"].startswith("("):
            if l := proche(s):
                l["precision"] = s["texte"].strip("() ")
    return lignes


def _objets_du_libelle(texte: str) -> list[str]:
    """Objets désignés par une ligne de l'inventaire (+ les mots précis absents du vocabulaire)."""
    entier = mots(texte)
    trouves = [cle for nom, cles in GROUPES.items() if nom in entier for cle in cles]
    # la phrase entière, puis chaque élément de l'énumération : « four, micro-ondes » désigne deux objets
    morceaux = [m for m in (mots(x) for x in re.split(r"[,;:()/+]", texte)) if m]
    reconnus = set()
    for cle, _, _, motif in _vocabulaire():
        touches = [m for m in morceaux if motif.search(m)]
        if touches or motif.search(entier):
            trouves += [cle, *ASSOCIES.get(cle, [])]
            reconnus.update(touches)
    for precis, general in (("linge_table", "linge_maison"), ("camping", "literie")):
        if precis in trouves and general in trouves:
            trouves.remove(general)  # les serviettes du linge de table, les matelas de camping
    for morceau in morceaux:
        if morceau in reconnus or any(nom in morceau for nom in GROUPES) or trouves and len(morceaux) == 1:
            continue
        for mot in re.findall(r"[a-z]{6,}", morceau):
            if mot not in _MOTS_VIDES and mot.rstrip("sx") not in _MOTS_VIDES:
                trouves.append("mot:" + mot.rstrip("sx"))
    return list(dict.fromkeys(trouves))


def lire_inventaire(source: Path | bytes) -> dict:
    """Relit un inventaire rempli. Lève ValueError (message affichable) si le document n'en est pas un."""
    try:
        doc = pdfium.PdfDocument(source if isinstance(source, bytes) else str(source))
    except Exception:
        raise ValueError("Ce fichier n'a pas pu être ouvert. Choisissez l'inventaire au format PDF.") from None
    try:
        pages = [_lignes(doc[i]) for i in range(min(len(doc), 20))]
        premiere = [s["texte"] for s in sorted(_segments(doc[0]), key=lambda s: -s["y"])] if len(doc) else []
        debut = mots(" ".join((doc[i].get_textpage().get_text_range() for i in range(min(len(doc), 2)))))
    finally:
        doc.close()
    if not debut and not any(pages):
        raise ValueError("Cet inventaire est une image (document scanné ou photographié) : l'outil ne peut pas le lire. "
                         "Choisissez la version PDF d'origine, si vous l'avez.")

    biens, totaux, total, attente, categorie, vus = [], {}, None, [], "", set()
    for lignes in pages:
        for l in lignes:
            libelle = l["libelle"]
            if libelle.upper().startswith("TOTAL"):
                nom = re.sub(r"(?i)^total\s+(biens en )?", "", libelle).strip()
                if "patrimoine" in nom.lower():
                    total = l["valeur"] if l["valeur"] is not None else total
                else:
                    piece = nom[:1].upper() + nom[1:]
                    for b in attente:
                        b["piece"] = piece
                        base = "/".join(mots(x).replace(" ", "-") for x in (piece, b["categorie"], b["libelle"]) if x)[:150]
                        cle, n = base, 2
                        while cle in vus:
                            cle, n = f"{base}-{n}", n + 1
                        vus.add(cle)
                        b["id"] = cle
                    biens += attente
                    totaux[piece] = (l["valeur"], sum(b["valeur"] for b in attente))
                attente, categorie = [], ""
                continue
            if l["valeur"] is None:
                if not l["puce"] and libelle.lower() != "divers":
                    categorie = libelle
                continue
            if not l["valeur"]:
                continue
            generique = libelle.lower() in ("autres", "divers")
            if generique:
                nom = f"{libelle[:1].upper()}{libelle[1:]}" + (f" : {l['precision']}" if l["precision"]
                                                              else f" ({categorie.lower()})" if categorie and libelle.lower() == "autres" else "")
                cherche = l["precision"]
            else:
                nom = libelle[:1].upper() + libelle[1:] + (f" ({l['precision']})" if l["precision"] else "")
                cherche = f"{libelle} {l['precision']}"
            attente.append({"libelle": nom, "valeur": l["valeur"], "categorie": "" if libelle.lower() == "divers" else categorie,
                            "objets": _objets_du_libelle(cherche)})

    if "inventaire" not in debut and len(totaux) < 3:
        raise ValueError("Ce document ne ressemble pas à un inventaire de biens. "
                         "Choisissez l'inventaire des biens mobiliers rempli, au format PDF.")
    if not biens:
        raise ValueError("Cet inventaire est vide : aucune valeur n'y est indiquée.")
    titulaire = next((premiere[i + 1] for i, t in enumerate(premiere[:-1]) if mots(t).startswith("profil")), "")
    description = []
    for i, t in enumerate(premiere):
        if mots(t).startswith("profil"):
            for suite in premiere[i + 2:i + 12]:
                if mots(suite).startswith("total"):
                    break
                description.append(suite.strip())
    return {"description": " ".join(description)[:600], "biens": biens, "total": total if total is not None else sum(b["valeur"] for b in biens), "titulaire": titulaire,
            "lecture_complete": all(v is None or abs(v - s) < 1 for v, s in totaux.values())}


# ---------------------------------------------------------------------------
# Objets vendus dans une facture
# ---------------------------------------------------------------------------
_PRIX = re.compile(r"\d+[.,] ?\d{2}(?!\d)")


def lignes_produits(brut: str, titre: str = "") -> list[tuple[str, str, str]]:
    """
    Lignes où peuvent figurer les produits vendus : (ligne d'origine, ligne simplifiée, fin de la ligne précédente).
    Sont retirées les mentions légales et les énumérations sans chiffre ni prix à proximité.
    """
    lignes = [(re.sub(r"\s+", " ", l).strip(), mots(l)) for l in (brut or "").splitlines() if l.strip()]
    legal = [bool(_LEGAL.search(m)) for _, m in lignes]
    phrase = [len(m) > 75 and not _PRIX.search(o) for o, m in lignes]
    for sens in (range(len(lignes)), range(len(lignes) - 1, -1, -1)):  # une phrase collée à une mention légale en fait partie
        precedent = False
        for i in sens:
            legal[i] = legal[i] or (phrase[i] and precedent)
            precedent = legal[i]
    prix = [bool(_PRIX.search(o)) for o, _ in lignes]
    resultat = [(titre, mots(titre), "")] if titre else []
    for i, (origine, simple) in enumerate(lignes):
        if legal[i] or not simple:
            continue
        # « - Lave-linge » seul au milieu d'une liste n'est pas un achat : il faut un chiffre, ou un prix tout proche
        puce = origine[0] in "-•·*"
        if not re.search(r"\d", origine) and (puce or not any(prix[max(0, i - 3):i + 7])):
            continue
        # un libellé peut commencer sur la ligne d'avant : « Casque pour PC et / PlayStation »
        avant = " ".join(lignes[i - 1][1].split()[-3:]) if i and not prix[i - 1] and not legal[i - 1] else ""
        resultat.append((origine, simple, avant))
    return resultat


def _extrait(ligne: str, n: int = 90) -> str:
    return ligne if len(ligne) <= n else ligne[:n - 1].rstrip() + "…"


def _vendu(motif: re.Pattern, simple: str, avant: str) -> bool:
    """Le mot désigne bien l'objet vendu, et non un accessoire ou un service qui s'y rapporte."""
    return any(not _ACCESSOIRES.search(f"{avant} {simple[:m.start()]}") for m in motif.finditer(simple))


def objets_dans_facture(produits: list[tuple[str, str, str]], rubrique: str) -> dict[str, str]:
    """Objets reconnus dans une facture : {identifiant: ligne de la facture qui le montre}."""
    if rubrique in RUBRIQUES_EXCLUES:
        return {}
    texte_entier = " ".join(l[1] for l in produits)
    doubles_acceptes = rubrique in RUBRIQUES_OBJETS and (rubrique == "Documents ajoutés" or bool(_FRANCAIS.search(texte_entier)))
    trouves: dict[str, str] = {}
    bloc = "|".join(l[1] for l in produits)
    for cle, surs, doubles, _ in _vocabulaire():
        motifs = [m for m in (surs, doubles if doubles_acceptes else None) if m and m.search(bloc)]  # tri rapide
        if motifs:
            ligne = next((o for o, simple, avant in produits if any(_vendu(m, simple, avant) for m in motifs)), None)
            if ligne is not None:
                trouves[cle] = ligne
    if "ordinateur" in trouves:  # Windows, mémoire, clavier intégré : des éléments de l'ordinateur, sauf s'ils ont leur propre prix
        for cle in ("composants", "logiciels", "clavier"):
            if cle in trouves and not _PRIX.search(trouves[cle]):
                del trouves[cle]
    return {cle: _extrait(o) for cle, o in trouves.items()}


def proposer(inventaire: dict, documents: list[dict]) -> list[dict]:
    """
    Propositions {bien, chemin, objet, extrait}. Chaque document : {chemin, rubrique, produits, objet (saisi par l'assuré)},
    et si possible « objets » (résultat déjà calculé de objets_dans_facture).
    """
    reconnus = {}
    for d in documents:
        trouves = dict(d["objets"]) if "objets" in d else objets_dans_facture(d["produits"], d["rubrique"])
        if d.get("objet"):  # nom donné à la main à une photo ou une facture : c'est l'indice le plus fiable
            for cle in _objets_du_libelle(d["objet"]):
                trouves[cle] = d["objet"]
        reconnus[d["chemin"]] = trouves
    propositions = []
    for bien in inventaire["biens"]:
        for d in documents:
            trouves, raisons = reconnus[d["chemin"]], []
            for cle in bien["objets"]:
                if cle in trouves:
                    raisons.append((nom_objet(cle), trouves[cle]))
                elif cle.startswith("mot:") and d["rubrique"] in RUBRIQUES_OBJETS:
                    motif = re.compile(rf"(?<![a-z0-9]){re.escape(cle[4:])}[sx]?(?![a-z0-9])")
                    for origine, simple, avant in d["produits"]:
                        if _vendu(motif, simple, avant):
                            raisons.append((nom_objet(cle), _extrait(origine)))
                            break
            if raisons:
                propositions.append({"bien": bien["id"], "chemin": d["chemin"], "objet": ", ".join(dict.fromkeys(r[0] for r in raisons)),
                                     "extrait": raisons[0][1]})
    return propositions
