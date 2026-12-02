# Test : lire le montant total des factures avec une IA

Ce dossier mesure si une IA lit correctement le **montant total TTC** des factures que le texte seul ne permet pas de lire : photos de tickets et PDF scannés. Le test s'appuie sur de fausses factures dont on connaît le vrai montant.

**Fournisseur retenu pour les tests : Gemini (Google), modèle `gemini-flash-lite-latest`.** Il est gratuit, rapide, et a donné 18 montants exacts sur 20 images. Mistral et une IA locale (Ollama) restent disponibles avec l'option `--fournisseur`.

## Comment ça marche

Chaque fichier suit le chemin le moins coûteux possible :

1. **PDF avec du texte** (facture reçue par e-mail) : le texte est lu avec `pypdf`, puis le montant est trouvé par `detecter_montant()` de `tableau_de_bord.py`. Pas d'IA, gratuit.
2. **Photo ou PDF scanné** : l'image est réduite à 1 600 px, ses métadonnées (dont le GPS) sont retirées, puis elle est envoyée à l'IA, qui renvoie le montant.

À la fin, le script compare chaque montant au vrai montant et calcule le total de toutes les factures.

## Résultats (2 décembre 2026, 30 fausses factures, Gemini `gemini-flash-lite-latest`)

| Type de document | Montants exacts | Méthode |
|---|---|---|
| PDF avec texte | 10 / 10 | Texte, sans IA |
| PDF scannés | 10 / 10 | IA |
| Photos nettes | 4 / 4 | IA |
| Photos moyennes | 3 / 3 | IA |
| Photos très floues | 1 / 3 | IA |

- Total lu : 11 198,56 €, pour un total réel de 11 158,42 € (écart de 40,14 €, dû aux deux photos floues).
- 1 à 3 secondes par image, 0 € de coût.
- Les pièges (total HT affiché, rendu monnaie, remises) n'ont jamais trompé l'IA.

**Limite importante : sur une photo illisible, l'IA invente un montant.** Sur les deux erreurs, elle a déclaré la photo « lisible » et donné des montants d'articles cohérents avec son faux total. Dans l'appli, il faut donc refuser les photos floues avant l'envoi et laisser chaque montant lu par l'IA « à vérifier ».

## Lancer le test

Prérequis : Windows, Python 3.13, et les bibliothèques de l'appli :

```powershell
python -m pip install pypdf pypdfium2 pillow fpdf2
```

Puis, dans ce dossier :

```powershell
# 1. Créer les fausses factures (12 par défaut, 30 pour refaire la mesure ci-dessus)
python generer_factures.py --nombre 30

# 2. Saisir la clé Gemini sans l'afficher (clé gratuite : https://aistudio.google.com/apikey)
$env:GEMINI_API_KEY = Read-Host "Clé Gemini" -MaskInput

# 3. Lancer le test
python tester_ia.py
```

La clé n'est jamais écrite dans un fichier. Il faut la saisir de nouveau dans chaque nouvelle fenêtre PowerShell.

Autres options utiles :

| Commande | Effet |
|---|---|
| `python tester_ia.py --sans-ia` | Aucune requête : montre seulement ce que lit le texte des PDF |
| `python tester_ia.py --tout-ia` | Envoie aussi les PDF avec texte à l'IA, pour comparer |
| `python tester_ia.py --modele gemini-3.5-flash-lite` | Autre modèle Gemini, si le quota du jour est atteint |
| `python tester_ia.py --dossier "C:\mes\photos"` | Vos propres fichiers (pas de comparaison, faute de vrai montant connu) |
| `python generer_factures.py --graine 7` | Un autre jeu de factures (même graine = mêmes factures) |

## Ce que l'on obtient

**La réponse de l'IA**, pour chaque image, au format JSON. Exemple réel pour une photo de ticket :

```json
{
  "magasin": "MARCHÉ FRAIS VIENNE",
  "date": "2025-04-14",
  "total_ttc": 136.6,
  "montants_articles": [15.9, 26.95, 20.0, 44.95, 35.99],
  "lisible": true,
  "commentaire": "Ticket parfaitement lisible."
}
```

`total_ttc` est le montant recherché. `montants_articles` sert à vérifier que le total ne dépasse pas la somme des articles.

**Le tableau dans PowerShell**, une ligne par facture, puis le bilan :

```
Fichier                          Méthode       Lu         Réel      Temps
05_ticket_photo_moyenne.jpg      IA        136,60 €   136,60 €  OK   1.1s
06_facture_pdf_texte.pdf         texte   1 616,90 €  1 616,90 €  OK   0.0s
16_facture_photo_difficile.jpg   IA        100,80 €   100,69 €  FAUX 0.9s
...
Total de toutes les factures, lu  : 11 198,56 €   (30/30 montants trouvés)
Total de toutes les factures, réel : 11 158,42 €   écart : 40,14 €
```

`OK` ou `FAUX` compare le montant lu au vrai montant. `ERR` signale une requête qui a échoué (quota, réseau) : elle n'entre pas dans les taux de réussite.

**Le fichier `factures_test/resultats.csv`**, qui s'ouvre dans Excel : les mêmes lignes, avec la réponse brute de l'IA dans la colonne `reponse_ia`.

## Les trois fournisseurs

| | Gemini (retenu pour les tests) | Mistral | Ollama |
|---|---|---|---|
| Option | `--fournisseur gemini` (par défaut) | `--fournisseur mistral` | `--fournisseur ollama` |
| Clé | `GEMINI_API_KEY` | `MISTRAL_API_KEY` | Aucune |
| Coût | Gratuit, environ 20 requêtes par jour et par modèle | Payant, quelques centimes par dossier | Gratuit |
| Données | Serveurs aux États-Unis ; l'offre gratuite peut réutiliser les données | Hébergé en Europe | Restent sur l'ordinateur |
| Usage conseillé | **Fausses factures uniquement** | Version Fényx avec de vraies factures | Vraies factures, mais lent sans carte graphique |

Pour Ollama : installer [Ollama](https://ollama.com), puis `ollama pull gemma3:4b` une fois.

## RGPD

Les factures de test sont inventées : magasins fictifs, client « M. ou Mme Exemple ». On peut les envoyer à n'importe quelle IA. Avec de vraies factures, l'image part chez le fournisseur, qui devient sous-traitant de Fényx. Ne jamais utiliser l'offre gratuite de Gemini pour de vraies factures.

## Fichiers

| Fichier | Rôle |
|---|---|
| `generer_factures.py` | Crée les fausses factures (PDF avec texte, PDF scannés, photos plus ou moins floues) et `verite.json`, la liste des vrais montants |
| `tester_ia.py` | Lit chaque facture (texte ou IA), compare au vrai montant, affiche le bilan et écrit `resultats.csv` |
| `factures_test/` | Créé par `generer_factures.py`, non versionné |
