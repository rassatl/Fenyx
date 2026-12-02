"""Dossiers d'exemple de l'espace expert : personnes, numéros et montants inventés."""
from __future__ import annotations

import datetime as dt
import hashlib

ASSURE_BASE = ("declaration", "identite", "rib")


def _il_y_a(jours: int, heure: int = 10) -> str:
    return dt.datetime.combine(dt.date.today() - dt.timedelta(days=jours), dt.time(heure)).isoformat()


def _dans(jours: int) -> str:
    return (dt.date.today() + dt.timedelta(days=jours)).isoformat()


# statuts : validées / reçues / à refaire ; contacts : [(jours, canal)] ; reception : jours depuis le dernier envoi
EXEMPLES = [
    dict(nom="Claire Fontaine", occupation="proprietaire", pret=True, sinistre=34, limite=6,
         validees=("mission", "contrat", "declaration", "identite", "rib", "pompiers"), recues=("justificatifs", "photos"),
         contacts=[(30, "e-mail"), (12, "SMS")], reception=1, inventaire=(47, 14445, 9),
         justificatifs=[("Lave-linge", "Facture", "Darty", 549.99), ("Canapé 3 places", "Facture", "IKEA", 699),
                        ("Téléviseur", "Ticket de caisse", "Boulanger", 499), ("Cuisine brûlée", "Photo de l'objet", "", None)]),
    dict(nom="Karim Belaïd", occupation="locataire", pret=False, sinistre=41, limite=-3,
         validees=("mission", "contrat", "declaration", "identite"), recues=(), contacts=[(36, "e-mail"), (20, "SMS")], reception=19),
    dict(nom="Monique Garnier", occupation="proprietaire", pret=False, sinistre=25, limite=20,
         validees=("mission", "contrat"), recues=(), contacts=[(15, "téléphone")]),
    dict(nom="Hugo Lemaire", occupation="locataire", pret=False, sinistre=12, limite=30,
         validees=("mission", "contrat", "pompiers", "identite", "declaration"), recues=(), refusees=(("inventaire", "valeurs non remplies"),),
         contacts=[(9, "e-mail"), (2, "SMS")], reception=4),
    dict(nom="Aïcha Diallo", occupation="locataire", pret=False, sinistre=3, limite=45,
         validees=("mission",), recues=(), contacts=[]),
    dict(nom="Famille Roussel", occupation="proprietaire", pret=True, sinistre=60, limite=4,
         validees="toutes", recues=(), contacts=[(52, "e-mail")], reception=8, inventaire=(21, 8900, 18),
         justificatifs=[("Salon de jardin", "Facture", "Leroy Merlin", 399), ("Store banne", "Facture", "Castorama", 890)]),
    dict(nom="Paul Nguyen", occupation="proprietaire", pret=False, sinistre=95, limite=-20,
         validees="toutes", recues=(), contacts=[(88, "téléphone")], reception=40, clos=15),
]


def creer_exemples(espace) -> None:
    for i, e in enumerate(EXEMPLES):
        ident = espace.enregistrer({
            "nom": e["nom"], "occupation": e["occupation"], "pret": e["pret"],
            "telephone": f"06 39 98 00 {i + 1:02}", "email": f"exemple{i + 1}@example.com", "assureur": "Assurance Exemple",
            "numero": f"EX-{dt.date.today().year}-{i + 101}", "date_sinistre": _dans(-e["sinistre"]), "date_limite": _dans(e["limite"])})["id"]
        chemin, d = espace._trouver(ident)
        d["exemple"] = True
        d["evenements"] = [{"le": _il_y_a(e["sinistre"] - 1, 9), "type": "note", "quoi": "Dossier créé"}]
        d["cree_le"] = d["evenements"][0]["le"]
        for n, (jours, canal) in enumerate(e["contacts"]):
            d["evenements"].append({"le": _il_y_a(jours), "type": "contact", "quoi": f"{'Relance' if n else 'Première demande'} par {canal}"})
        recu = _il_y_a(e["reception"], 14) if "reception" in e else ""
        refus = dict(e.get("refusees", ()))
        for p in d["pieces"]:
            if e["validees"] == "toutes" and p["obligatoire"] or p["code"] in e["validees"]:
                p["statut"] = "validee"
            elif p["code"] in e["recues"]:
                p["statut"] = "recue"
            elif p["code"] in refus:
                p.update(statut="refusee", motif=refus[p["code"]])
            if p["statut"] != "manquante":
                p["maj_le"] = recu or d["cree_le"]
        for objet, nature, magasin, montant in e.get("justificatifs", ()):
            d["justificatifs"].append({"id": hashlib.sha256(objet.encode()).hexdigest()[:16], "objet": objet, "nature": nature,
                                       "date": _dans(-500 - 40 * len(objet)) if magasin else "", "magasin": magasin, "montant": montant, "recu_le": recu})
        if "inventaire" in e:
            d["inventaire"] = dict(zip(("nb", "total", "justifies"), e["inventaire"]), recu_le=recu)
        if recu:
            nb = len(d["justificatifs"])
            d["evenements"].append({"le": recu, "type": "reception", "quoi": f"Envoi de l'assuré : {nb} nouveaux justificatifs" if nb else "Pièces reçues par e-mail"})
        if "clos" in e:
            d["clos_le"] = _il_y_a(e["clos"])
            d["evenements"].append({"le": d["clos_le"], "type": "note", "quoi": "Dossier clôturé"})
        d["evenements"].sort(key=lambda x: x["le"])
        espace._ecrire(chemin, d)
