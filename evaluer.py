"""
Mesure la brique d'IA sur le jeu de test (10 documents fictifs).

  python evaluer.py                # règles + OCR seulement
  python evaluer.py --mistral      # avec le second avis de Mistral quand les règles hésitent
  python evaluer.py --mistral-seul # Mistral classe seul chaque document, comparé aux règles

Les deux options Mistral demandent la clé MISTRAL_API_KEY.
Écrit le détail dans jeu_de_test/resultats.md (ou resultats_mistral.md avec --mistral-seul).
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

import ia_documents as ia

ICI = Path(__file__).parent
JEU = ICI / "jeu_de_test"


def comparer_mistral(attendus) -> None:
    """Mistral classe seul le texte lu de chaque document. Les règles sont mesurées sur les mêmes documents."""
    import os
    if not os.environ.get("MISTRAL_API_KEY"):
        sys.exit("Définissez d'abord la clé : $env:MISTRAL_API_KEY = \"votre_cle\"")
    lignes, debut = [], time.time()
    for a in attendus:
        chemin = JEU / "documents" / a["fichier"]
        texte, _ = ia.lire_texte(chemin)
        regles = ia.analyser(chemin, second_avis=False)
        ia.ERREUR_MISTRAL = ""
        if len(texte.split()) < 5:  # rien à lire : même règle que la brique, c'est une photo
            code, conf, ia.ERREUR_MISTRAL = "photos", 1.0, ""
        else:
            avis = ia.avis_mistral(texte)
            code, conf = avis if avis else ("pas de réponse", 0.0)
        lignes.append({**a, "mistral": code, "conf": conf, "erreur": ia.ERREUR_MISTRAL, "regles": regles["type"]})
        print(f"{a['fichier']} : attendu {a['type']}, Mistral {code}, règles {regles['type']}")
        time.sleep(1.2)  # l'offre gratuite limite à environ 1 requête par seconde
    duree = time.time() - debut
    if not any(l["erreur"] == "" and l["mistral"] not in ("pas de réponse", "photos") for l in lignes):
        erreurs = [l["erreur"] for l in lignes if l["erreur"]]
        sys.exit(f"Mistral n'a répondu à aucun document. Erreur : {erreurs[0] if erreurs else 'inconnue'}")

    m_ok = sum(l["mistral"] == l["type"] for l in lignes)
    r_ok = sum(l["regles"] == l["type"] for l in lignes)
    n = len(lignes)
    sortie = ["# Mistral seul comparé aux règles", "",
              "Méthode : texte lu par OCR (ou directement dans le PDF), masqué (e-mail, téléphone, IBAN, numéros), "
              "puis envoyé à mistral-small-latest avec la consigne de `ia_documents.avis_mistral`. "
              "Un document sans texte lisible (moins de 5 mots) est classé photo sans appel, comme dans la brique.",
              f"Durée : {duree:.1f} s pour {n} documents, attente de 1,2 s comprise entre deux appels", "",
              "| Méthode | Type de pièce reconnu |", "|---|---|",
              f"| Règles + OCR | {r_ok}/{n} |", f"| Mistral seul | {m_ok}/{n} |", "",
              "## Détail", "", "| Document | Attendu | Mistral | Confiance Mistral | Règles |", "|---|---|---|---|---|"]
    for l in lignes:
        sortie.append(f"| {l['fichier']} | {l['type']} | {'✓' if l['mistral'] == l['type'] else '✗'} {l['mistral']} | "
                      f"{l['conf']:.2f} | {'✓' if l['regles'] == l['type'] else '✗'} {l['regles']} |")
    erreurs = [l for l in lignes if l["mistral"] != l["type"]]
    sortie += ["", "## Erreurs de Mistral, une par une", ""]
    sortie += [f"- **{l['fichier']}** ({l['remarque']}) : {l['mistral']} au lieu de {l['type']}"
               + (f" ({l['erreur']})" if l["erreur"] else "") for l in erreurs] or ["Aucune erreur."]
    texte = "\n".join(sortie) + "\n"
    (JEU / "resultats_mistral.md").write_text(texte, encoding="utf-8")
    print("\n" + texte)


def main() -> None:
    avec_mistral = "--mistral" in sys.argv
    if not ia.ocr_disponible():
        sys.exit("Tesseract n'est pas installé ou introuvable : impossible de lire les photos et les PDF scannés.\n"
                 "Indiquez son chemin avec la variable TESSERACT_CMD.")
    if ia.pdfium is None:
        sys.exit("Il manque pypdfium2 pour lire les PDF scannés : python -m pip install pypdfium2")
    if "fra" not in ia.langues():
        print("Attention : la langue française de Tesseract n'est pas installée, la lecture sera moins bonne.\n")
    with open(JEU / "attendus.csv", encoding="utf-8") as f:
        attendus = list(csv.DictReader(f, delimiter=";"))
    if "--mistral-seul" in sys.argv:
        return comparer_mistral(attendus)

    lignes, debut = [], time.time()
    for a in attendus:
        r = ia.analyser(JEU / "documents" / a["fichier"], second_avis=avec_mistral)
        montant_ok = None
        if a["montant"]:
            montant_ok = r["montant"] is not None and abs(r["montant"] - float(a["montant"])) < 0.01
        date_ok = (r["date"] == a["date"]) if a["date"] else None
        lignes.append({**a, "predit": r["type"], "confiance": r["confiance"], "source": r["source"],
                       "montant_lu": r["montant"], "date_lue": r["date"], "type_ok": r["type"] == a["type"],
                       "montant_ok": montant_ok, "date_ok": date_ok})
    duree = time.time() - debut

    def taux(cle):
        valeurs = [l[cle] for l in lignes if l[cle] is not None]
        return sum(valeurs), len(valeurs)

    t_ok, t_n = taux("type_ok")
    m_ok, m_n = taux("montant_ok")
    d_ok, d_n = taux("date_ok")
    types = sorted({l["type"] for l in lignes} | {l["predit"] for l in lignes})

    sortie = [f"# Résultats de la brique d'IA sur le jeu de test",
              "", f"Méthode : {'règles + OCR + second avis Mistral' if avec_mistral else 'règles + OCR Tesseract, sans appel externe'} (langues : {ia.langues()})",
              f"Durée : {duree:.1f} s pour {len(lignes)} documents ({duree / len(lignes):.1f} s par document)", "",
              "| Mesure | Score |", "|---|---|",
              f"| Type de pièce reconnu | **{t_ok}/{t_n}** ({100 * t_ok / t_n:.0f} %) |",
              f"| Montant lu (documents qui en ont un) | {m_ok}/{m_n} |",
              f"| Date lue (documents qui en ont une) | {d_ok}/{d_n} |", "",
              "## Détail document par document", "",
              "| Document | Attendu | Prédit | Confiance | Lecture | Montant lu | Date lue |", "|---|---|---|---|---|---|---|"]
    for l in lignes:
        marque = "✓" if l["type_ok"] else "✗"
        sortie.append(f"| {l['fichier']} | {l['type']} | {marque} {l['predit']} | {l['confiance']:.2f} | {l['source']} | "
                      f"{l['montant_lu'] if l['montant_lu'] is not None else '–'} | {l['date_lue'] or '–'} |")
    sortie += ["", "## Matrice de confusion (lignes : attendu, colonnes : prédit)", "",
               "| | " + " | ".join(types) + " |", "|---" * (len(types) + 1) + "|"]
    for vrai in types:
        sortie.append(f"| **{vrai}** | " + " | ".join(
            str(sum(1 for l in lignes if l["type"] == vrai and l["predit"] == p) or "") for p in types) + " |")
    erreurs = [l for l in lignes if not l["type_ok"] or l["montant_ok"] is False or l["date_ok"] is False]
    sortie += ["", "## Erreurs, une par une", ""]
    if not erreurs:
        sortie.append("Aucune erreur sur ce jeu de test.")
    for l in erreurs:
        quoi = []
        if not l["type_ok"]:
            quoi.append(f"type {l['predit']} au lieu de {l['type']}")
        if l["montant_ok"] is False:
            quoi.append(f"montant {l['montant_lu']} au lieu de {l['montant']}")
        if l["date_ok"] is False:
            quoi.append(f"date {l['date_lue']} au lieu de {l['date']}")
        sortie.append(f"- **{l['fichier']}** ({l['remarque']}) : " + " ; ".join(quoi))
    texte = "\n".join(sortie) + "\n"
    (JEU / "resultats.md").write_text(texte, encoding="utf-8")
    print(texte)


if __name__ == "__main__":
    main()
