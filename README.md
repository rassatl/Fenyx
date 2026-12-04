# Fényx

Après un incendie, il faut prouver tout ce qu'on a perdu. Le sinistré cherche ses factures, l'expert attend les pièces. Fényx relie les deux avec deux outils :

| Outil | Pour qui | À quoi il sert |
|---|---|---|
| **Mes factures** | Le sinistré | Retrouver ses factures dans Gmail, les relier à l'inventaire de ses biens, ajouter des photos, envoyer son dossier |
| **Espace expert** | L'expert | Créer un dossier à partir d'un contrat ou d'un inventaire, suivre les pièces reçues, voir qui relancer, valider ou demander à refaire, générer le rapport |

![Architecture de la solution](Schéma/Schema-Fenyx.png)

Pour le voir fonctionner : [la vidéo de démonstration](D%C3%A9mo%20vid%C3%A9o/Vid%C3%A9o%20d%C3%A9mo%20F%C3%A9nyx%20%282%20minutes%29.mp4) (2 minutes, sans son, données fictives).

C'est un prototype étudiant : il tourne sur un ordinateur Windows, sans hébergement en ligne.

## Installer

Il faut Windows et [Python](https://www.python.org/downloads/), version 3.10 ou plus récente (développé et testé avec la 3.13). Pendant l'installation de Python, cocher **Add python.exe to PATH**.

1. Récupérer le projet : `git clone https://github.com/rassatl/Fenyx.git`, ou bouton vert **Code** puis **Download ZIP** sur GitHub (extraire le ZIP en entier).
2. Dans le dossier, double-cliquer sur **`Installer Fényx.cmd`**. Il installe les bibliothèques et met les icônes **Mes factures** et **Espace expert** sur le Bureau. Si Windows affiche un avertissement, cliquer sur **Informations complémentaires**, puis **Exécuter quand même**.

**Après une mise à jour** (`git pull`), rouvrir les outils avec leurs icônes. Un outil reste ouvert en arrière-plan même quand son onglet est fermé : l'icône ferme l'ancienne version et ouvre la nouvelle.

Les icônes pointent vers ce dossier : s'il est déplacé, relancer `Installer Fényx.cmd`.

Pour lire les photos et les PDF scannés, installer aussi [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) en cochant la langue française. Sans lui, l'appli fonctionne, mais ne lit que les PDF qui contiennent du texte.

**Sans les icônes**, dans un terminal ouvert dans ce dossier :

```powershell
python -m pip install -r requirements.txt
```

```powershell
python telecharger_factures.py --ouvrir
```

```powershell
python expert.py
```

Chaque outil s'ouvre dans le navigateur. Utiliser un terminal par outil.

## Se connecter à « Mes factures »

1. À la première ouverture, le sinistré indique son adresse Gmail. **Son expert doit déjà avoir créé son dossier avec cette adresse** : sinon, l'entrée est refusée et la page explique quoi faire. L'adresse est ensuite retenue sur l'ordinateur.
   - Si l'expert utilise un autre ordinateur, la première connexion se fait sur le même Wi-Fi que lui : « Mon expert utilise un autre ordinateur », puis l'expert accepte la demande.
   - Une fois relié, le sinistré garde son accès même si l'espace expert est fermé.
2. À la première recherche, l'outil demande le **code d'accès Google** (16 lettres). Le bouton « Obtenir mon code sur Google » ouvre la bonne page avec le bon compte. La validation en deux étapes doit être activée : sinon, Google affiche un robot cassé. La page Aide contient un guide en images.

Le code n'est jamais enregistré : il faut le redonner après chaque fermeture. « Changer de compte », dans le menu, permet à une autre personne de se connecter. Chaque compte a son propre dossier de factures.

La connexion par e-mail indique quel compte utiliser, elle ne protège pas l'ordinateur : c'est le code de Google qui donne accès à la boîte mail.

## Utiliser

Ouvrir les outils avec les icônes **Mes factures** et **Espace expert**. Ils s'affichent dans le navigateur.

1. **L'expert** clique sur **Créer un dossier depuis un PDF** et choisit l'un de ces documents :
   - le contrat d'habitation (assurance ou location) : Fényx y cherche le nom, l'adresse du logement, l'assureur et le statut (propriétaire ou locataire), et range le contrat dans les pièces ;
   - l'inventaire des biens (modèle MAIF rempli) : Fényx y lit le nom et la liste des biens. Il peut aussi être ajouté plus tard, sur sa ligne dans le dossier.
2. Il indique l'adresse e-mail du sinistré, puis crée le dossier. Il n'y a aucun lien à envoyer.
3. **Le sinistré** se connecte à « Mes factures » avec cette même adresse. Les pièces demandées et son inventaire s'affichent. Sans dossier à cette adresse, il ne peut pas entrer.
4. Il lance la recherche dans ses e-mails. L'outil garde les factures et écarte les devis, contrats, billets, etc.
5. Il confirme les factures proposées pour chaque bien et ajoute ses photos.
6. Il envoie ses justificatifs et les autres pièces à l'expert, qui reçoit les factures et les photos dans deux PDF séparés.
7. **L'expert** ouvre chaque pièce avec l'œil, sans quitter le dossier, puis la valide ou demande à la refaire, avec la raison. Dans l'onglet **Biens et justificatifs**, l'œil de chaque ligne montre seulement les pages de cet achat. Le sinistré voit la réponse. L'onglet **Historique** garde l'heure, l'auteur et le détail de chaque changement (ancienne et nouvelle valeur, raison d'un refus, fichier reçu).

Le sinistré peut aussi télécharger son dossier en un seul PDF ou imprimer la liste de ses objets.

## Montrer la démo

Double-cliquer sur `Démo vidéo\Lancer la démo.cmd`. Les deux outils s'ouvrent avec des personnes et des factures inventées, et une fausse boîte Gmail. Les vrais dossiers ne sont pas touchés, et les vrais outils peuvent rester ouverts.

Dans la fenêtre noire, taper un numéro de 2 à 7 pour revenir au début d'une scène. Le détail est dans [Scénario.md](D%C3%A9mo%20vid%C3%A9o/Sc%C3%A9nario.md).

## Où sont les données

Les données sont sur le Bureau, hors de ce dossier :

| Dossier | Contenu |
|---|---|
| `Factures` | Factures rangées par catégorie, photos ajoutées, inventaire et dossier du sinistré (`Factures (adresse)` pour les comptes suivants) |
| `Dossiers sinistrés` | Un dossier par assuré : pièces reçues et suivi |

- L'adresse connectée est dans `%LOCALAPPDATA%\Fenyx\compte.json`, hors du projet elle aussi.
- Rien n'est supprimé ni marqué comme lu dans Gmail.
- Les outils ne sont accessibles que depuis l'ordinateur. Deux options, à activer soi-même, les ouvrent au Wi-Fi : l'accès depuis un téléphone (sinistré) et l'accès depuis un autre ordinateur (expert, dans « Accès de l'assuré »).
- Sur un même ordinateur, il suffit de se connecter avec l'adresse du dossier pour voir les pièces demandées et l'inventaire. Par le Wi-Fi, l'expert doit accepter chaque nouvel ordinateur, en vérifiant le code affiché des deux côtés.
- Si l'expert change l'adresse e-mail d'un dossier, l'ancienne adresse n'y a plus accès.
- **Les données ne sont pas chiffrées.** Utiliser des dossiers fictifs pour les démonstrations.

## Ce qui est automatique, et ce qui ne l'est pas

- Le tri des factures, la lecture des montants et les rapprochements avec l'inventaire suivent des règles écrites dans le code. Ce sont des propositions : le sinistré confirme et vérifie les montants.
- Les photos et les PDF scannés sont lus par reconnaissance de caractères (OCR, Tesseract), dans `ia_documents.py`. Quand le sinistré envoie une pièce, l'espace expert affiche le type de document reconnu et un niveau de confiance, et signale un document qui ne correspond pas à la pièce demandée. Mesure sur 10 documents de test et choix techniques : [CARNET_DE_BORD.md](CARNET_DE_BORD.md).
- L'espace expert signale les pièces qui portent une **marque d'IA** (`origine_ia.py`) : étiquette d'origine C2PA ou IPTC, nom ou réglages d'un générateur d'images, étoile visible de Gemini, mention « généré par IA ». L'indication donne l'outil s'il est connu et une confiance élevée ou moyenne. C'est une information : elle ne bloque rien, l'assuré ne la voit pas et elle n'entre pas dans le rapport. Tout se fait sur l'ordinateur.
- **Une pièce sans marque n'est pas forcément authentique.** Une capture d'écran, une messagerie ou un réenregistrement effacent l'étiquette, et le filigrane invisible de Google et d'OpenAI (SynthID) ne peut pas être lu par Fényx.
- « Mes factures » réduit les photos avant l'envoi, ce qui efface les étiquettes. Une image JPEG ou PNG qui porte une marque d'IA est donc envoyée telle quelle, avec ses autres informations (date, parfois lieu de la prise de vue).
- Un second avis de Gemini (Google) est prévu pour les documents incertains, seulement si la variable `GEMINI_API_KEY` est définie. La clé est gratuite sur aistudio.google.com. Sans clé, rien ne sort de l'ordinateur.
- Quand toutes les pièces obligatoires sont validées, l'expert peut **générer un rapport**. Gemini rédige les textes, l'expert les relit et les corrige, puis l'outil crée le PDF. Les tableaux, les totaux et les contrôles sont calculés par le code, pas par l'IA. Un montant écrit par Gemini qui n'existe pas dans le dossier est signalé.
- Le rapport est le seul moment où la description, la liste des biens, les justificatifs et le texte des documents utiles partent chez Google, après un clic de l'expert. Le nom, l'adresse, l'e-mail, le téléphone et les longs numéros sont masqués. La pièce d'identité, le RIB, les relevés et les photos ne sont pas envoyés. Un autre nom cité dans un document peut rester visible.
- La clé Gemini se colle dans la fenêtre « Générer le rapport » la première fois. Elle est gardée, non chiffrée, dans `%LOCALAPPDATA%\Fenyx\gemini.txt`. La variable `GEMINI_API_KEY` marche aussi.
- Le sinistré **n'est pas encore prévenu automatiquement** : l'expert prévient lui-même le sinistré qu'il peut se connecter.

## Limites actuelles

- Windows et Gmail uniquement.
- Les deux outils communiquent sur le même ordinateur ou le même Wi-Fi. La liaison entre deux ordinateurs n'a pas encore été testée en conditions réelles.
- Seul le modèle d'inventaire de la MAIF est lu.
- La lecture des photos et des PDF scannés a été mesurée sur des documents fictifs propres, pas encore sur de vrais documents. L'écriture manuscrite n'est pas lue.
- La détection des marques d'IA a été testée sur des fichiers fabriqués par nous, pas encore sur de vraies images de ChatGPT ou de Gemini. Les images WebP et HEIC perdent leur étiquette à l'envoi.
- La liste des pièces à fournir doit être validée par un expert.
- Un usage réel demanderait un hébergement sécurisé et un cadre RGPD.

## Les fichiers

| Fichier | Rôle |
|---|---|
| `Installer Fényx.cmd` | À double-cliquer une fois : bibliothèques (`requirements.txt`) et icônes du Bureau |
| `telecharger_factures.py` | Lance « Mes factures » ; cherche et trie les factures de Gmail |
| `tableau_de_bord.py` | Serveur de « Mes factures » : dossier, montants, PDF, envoi, téléphone, échanges avec l'expert |
| `modele_tableau_de_bord.html` | Page de « Mes factures » |
| `compte.py` | Adresse connectée et dossier de chaque compte |
| `modele_connexion.html` | Écran de connexion de « Mes factures » |
| `expert.py` | Lance « Espace expert » : dossiers, pièces, relances, accès des assurés |
| `modele_expert.html` | Page de « Espace expert » |
| `inventaire.py` | Lit l'inventaire des biens et propose les factures correspondantes |
| `contrat.py` | Lit un contrat d'habitation (assurance ou location) pour préremplir un dossier |
| `categories.py` | Catégories de factures et mots qui servent à les reconnaître |
| `ia_documents.py` | Brique d'IA : lecture des photos et PDF scannés (OCR), type de pièce, confiance, montant et date |
| `origine_ia.py` | Marques laissées par une IA générative dans une pièce |
| `rapport.py` | Rapport d'expertise : calculs, textes rédigés par Gemini, PDF |
| `evaluer.py` | Mesure la brique d'IA sur le jeu de test |
| `jeu_de_test\` | 10 documents fictifs, bonnes réponses et résultats |
| `jeu_de_test\tester_origine.py` | Vérifie la détection des marques d'IA |
| `CARNET_DE_BORD.md` | Choix techniques, résultats et erreurs de la brique d'IA |
| `pieces_a_fournir.csv` | Les 18 pièces du dossier après un incendie |
| `exemples_expert.py` | Dossiers d'exemple, à personnes inventées, de l'espace expert |
| `Démo vidéo\` | Version de démonstration, scénario et vidéo |
| `Schéma\` | Architecture de la solution (draw.io et image) |

## Modifier

| Pour changer… | Modifier |
|---|---|
| Les pièces demandées | `pieces_a_fournir.csv`, avec Excel |
| Le classement d'un magasin | `categories.py` : ajouter son nom dans la bonne liste |
| Les objets reconnus dans les factures | `OBJETS`, dans `inventaire.py` |
| L'apparence | les fichiers `modele_….html`, puis recharger la page |

Après une modification d'un fichier `.py`, il faut redémarrer les outils : fermer l'onglet ne suffit pas, car ils continuent à tourner sans fenêtre. Cette commande arrête les deux, puis il suffit de les rouvrir avec les icônes :

```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -match 'telecharger_factures\.py|expert\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId }
```

Sans cela, ils s'arrêtent seuls après une longue inactivité (4 h pour « Mes factures », 10 h pour « Espace expert »).

Commandes utiles, en plus des icônes :

```powershell
python telecharger_factures.py --essai --jours 90
```

Montre ce qui serait gardé sur les 90 derniers jours, sans rien enregistrer.

```powershell
python telecharger_factures.py --help
```

Liste toutes les options.

Adresses locales : « Mes factures » sur `http://127.0.0.1:8765`, « Espace expert » sur `http://127.0.0.1:8785`.

## Avant de partager le projet

Ne jamais joindre les dossiers `Factures` et `Dossiers sinistrés` du Bureau. Le code ne contient aucune adresse personnelle.
