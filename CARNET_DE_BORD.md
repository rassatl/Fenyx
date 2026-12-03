# Carnet de bord : la brique d'IA de Fényx

Équipe Fényx (équipe 3) · séance du 2 décembre 2026 · branche `feature/ia-ocr`

## La question testée

Quand un sinistré envoie une photo ou un PDF scanné, Fényx peut-il dire de quelle pièce il s'agit (RIB, facture, attestation de prêt…), lire le montant et la date, et prévenir l'expert quand le document ne correspond pas à la pièce demandée ?

Avant cette brique, l'appli ne lisait que les PDF qui contiennent du texte. Une photo de facture ou un document scanné n'était reconnu que par le nom du fichier, et son montant n'était pas lu.

## Entrée, sortie, brique

| Entrée | Sortie | Brique |
|---|---|---|
| Photo ou PDF déposé par le sinistré | Type de pièce, confiance, montant, date | Lecture d'image (OCR) puis classification du texte |

## Nos choix techniques

1. **Une règle avant l'IA.** Un RIB contient « IBAN », une attestation de prêt « capital restant dû », un devis « bon pour accord ». Des indices pondérés suffisent à classer la plupart des documents une fois le texte lu. Nous n'avons pas entraîné de modèle : il nous aurait fallu des centaines de vrais documents, que nous n'avons pas.
2. **L'IA sert à lire, pas à décider.** Le seul modèle appris est celui de Tesseract (apprentissage profond, réseau LSTM), qui transforme une image en texte. Il est gratuit, tourne sur l'ordinateur et lit le français.
3. **Une confiance affichée.** Chaque mot-clé trouvé rapporte des points au type de document correspondant (par exemple 4 pour « IBAN », 2 pour « titulaire du compte »). Le type qui a le plus de points gagne. La confiance est la moyenne de deux nombres :
   - l'écart avec le deuxième type : (points du 1er − points du 2e) / points du 1er ;
   - la quantité d'indices : points du 1er / 8, plafonnée à 1.

   Exemple : une capture d'appli bancaire avec un IBAN masqué obtient 6 points pour le RIB et 2 pour le relevé de compte (colonnes « Débit » et « Crédit »). Écart : (6 − 2) / 6 = 0,67. Quantité : 6 / 8 = 0,75. Confiance : (0,67 + 0,75) / 2 = 71 %. Ce n'est pas une probabilité, c'est un indice que nous avons défini. Sous 60 %, l'expert voit « À vérifier ». Sous 3 points, le document est classé « photo » s'il contient très peu de texte, sinon « type non reconnu ».
4. **Rien ne sort de l'ordinateur par défaut.** Un second avis de Gemini (Google) est prévu pour les documents incertains, seulement si une clé `GEMINI_API_KEY` est définie. Les e-mails, téléphones, IBAN et longs numéros sont masqués avant l'envoi.
5. **Jamais bloquant.** Si Tesseract n'est pas installé ou si l'analyse échoue, l'appli fonctionne comme avant.

Voies écartées : Teachable Machine classe des images par leur apparence, alors qu'ici c'est le texte qui distingue un RIB d'un relevé. Un modèle Hugging Face de lecture de documents demandait PyTorch et plusieurs gigaoctets, trop lourd pour un prototype qui tourne sur un ordinateur portable.

## Le jeu de test

10 documents fictifs, fabriqués par `jeu_de_test/generer.py`, avec les bonnes réponses dans `jeu_de_test/attendus.csv`. Ce sont des photos (de travers, floues, mal éclairées) ou des PDF scannés sans texte : 2 factures, un RIB, une carte d'identité, une attestation de prêt, une attestation de propriété, un devis, une attestation des pompiers, un relevé de compte et une photo de dégâts.

Les cas pièges sont voulus : le relevé vient de la même banque que le RIB, le devis contient des montants comme une facture, l'attestation de prêt contient plusieurs dates et montants.

## Résultats

Commande : `python evaluer.py` (détail dans `jeu_de_test/resultats.md`).

| Mesure | Première version | Après correction |
|---|---|---|
| Type de pièce reconnu | 10/10 | 10/10 |
| Montant lu | 3/3 | 3/3 |
| Date lue | 4/6 | 6/6 |

Durée : environ 0,6 seconde par document.

## Gemini comparé aux règles

Nous avons d'abord essayé Mistral, mais son API demande un paiement à l'usage, même sur l'offre gratuite. Nous sommes passés à Gemini, qui a une offre gratuite sans carte bancaire. Le texte lu par l'OCR, masqué, est envoyé à `gemini-flash-lite-latest` (`python evaluer.py --gemini-seul`, détail dans `jeu_de_test/resultats_gemini.md`).

| Méthode | Type de pièce reconnu | Temps par document | Données envoyées hors de l'ordinateur |
|---|---|---|---|
| Règles + OCR | 10/10 | environ 0,6 s | aucune |
| Gemini seul | 10/10 | environ 2 s de plus par appel | le texte masqué |

Gemini reconnaît tous les documents sans qu'on lui ait écrit de règle, avec une confiance de 0,95 à 1. Les règles font aussi bien, plus vite, gratuitement et sans rien envoyer. Cela confirme la règle d'or du cours : une règle simple suffit pour ces documents, et Gemini reste un second avis pour les cas où les règles hésitent.

Le premier essai avec `gemini-flash-latest` a échoué (erreur 503, modèle surchargé). Le code réessaie maintenant deux fois, et le modèle par défaut est `gemini-flash-lite-latest`. En offre gratuite, Google peut utiliser les textes envoyés pour améliorer ses produits : c'est acceptable pour nos documents fictifs, pas pour de vrais dossiers de sinistrés.

## Les erreurs, une par une

- **Dates (première version)** : l'attestation de prêt donnait le 30/09/2026 (date du capital restant dû) au lieu du 6 octobre 2026 (date du document). L'attestation de propriété donnait la date de l'acte de vente de 2015. Correction : la date retenue est celle annoncée par « Date : », « Fait à …, le », « Établi le » ou « Le … » en début de ligne.
- **Documents de la démo (second test)** : nous avons passé les 5 documents du dossier `Démo vidéo/À déposer`, écrits par un autre membre de l'équipe. Résultat 3/5. L'inventaire était classé « contrat de location » à cause de la phrase « logement donné à bail », et son titre coupé sur deux lignes n'était pas reconnu. La fausse pièce d'identité, qui ne dit que « Pièce d'identité », n'était pas reconnue. Correction : le texte est lu sur une seule ligne, le mot « bail » seul pèse moins lourd, « pièce d'identité » est ajouté. Résultat 5/5.

## Ce que ce score ne prouve pas

- Nous avons écrit à la fois les règles et les documents de test : le risque de biais est réel.
- Après les corrections, les dates du jeu de test et les 5 documents de la démo ne sont plus des exemples « jamais vus ».
- Les documents sont propres : police nette, une seule page, aucun texte manuscrit.
- Les règles et Gemini ont été mesurés sur les mêmes 10 documents. Ce n'est donc pas un test jamais vu pour les règles, alors que ça en est un pour Gemini.

La vraie mesure demandera 30 à 50 vrais documents anonymisés, fournis par un expert indépendant.

## Repérer une pièce créée par une IA

L'expert voit si une pièce porte une marque laissée par une IA. Nous cherchons des **marques**, nous n'essayons pas de deviner à partir de l'apparence de l'image.

Pourquoi ce choix : les détecteurs qui jugent l'apparence se trompent plus souvent quand l'image a été compressée, ce qui est le cas de presque toutes les photos envoyées. Après un incendie, une fausse alerte ferait soupçonner une famille sinistrée à tort. Une marque, elle, se montre et s'explique.

| Indice cherché | Confiance affichée |
|---|---|
| Étiquette C2PA ou IPTC « créé par une IA » ou « retouché avec une IA » | élevée |
| Nom ou réglages d'un générateur (Midjourney, Stable Diffusion, ComfyUI…) | élevée |
| Étoile de Gemini visible en bas à droite | moyenne |
| Mention « généré par IA » ou reste de réponse de ChatGPT dans le texte | moyenne |

La confiance n'est pas un pourcentage : nous n'avons pas de mesure sur de vrais dossiers qui permettrait d'en calculer un.

Mesures (`python jeu_de_test/tester_origine.py`) :

- 25 fichiers fabriqués : tous donnent le résultat attendu, y compris les pièges (photo certifiée d'un téléphone, facture d'un abonnement ChatGPT).
- 16 documents ordinaires du jeu de test et de la démo : aucune alerte. La photo `Bureau avant l'incendie.jpg` de la démo, dont nous avons fabriqué l'étiquette, est bien signalée.
- Étoile de Gemini : posée sur 78 images à deux niveaux de transparence, elle est retrouvée 124 fois sur 156. Les échecs viennent surtout des fonds blancs, où une étoile blanche ne se voit pas. Sur 546 images ou recadrages sans étoile, aucune fausse alerte.

Ce que ces chiffres ne prouvent pas : les étiquettes et l'étoile ont été fabriquées par nous d'après les normes et des descriptions publiques. Il faut refaire l'essai avec de vraies images de ChatGPT et de Gemini.

Erreur trouvée en route : « Mes factures » réenregistrait chaque photo avant l'envoi, ce qui effaçait l'étiquette. Les images marquées partent maintenant telles quelles, et l'analyse se fait sur le fichier d'origine.

## Plan B pour la démo

Si l'OCR ne fonctionne pas sur l'ordinateur de démonstration, un membre de l'équipe joue la brique (« magicien d'Oz ») : il annonce le type de pièce et le montant pendant que l'autre dépose le document.

## Prochaines étapes

1. Récupérer de vrais documents anonymisés auprès d'un expert et refaire la mesure.
2. Pour de vrais dossiers, passer à une offre payante de Gemini (textes non réutilisés par Google) ou à un modèle local (Ollama), qui éviterait d'envoyer les documents hors de l'ordinateur.
3. Afficher aussi la confiance côté sinistré, au moment où il dépose une pièce.
