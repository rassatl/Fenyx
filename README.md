# Fényx

Après un incendie, il faut prouver tout ce qu'on a perdu. Le sinistré cherche ses factures, l'expert attend les pièces. Fényx relie les deux avec deux outils :

| Outil | Pour qui | À quoi il sert |
|---|---|---|
| **Mes factures** | Le sinistré | Retrouver ses factures dans Gmail, les relier à l'inventaire de ses biens, ajouter des photos, envoyer son dossier |
| **Espace expert** | L'expert | Créer un dossier à partir d'un inventaire, suivre les pièces reçues, voir qui relancer, valider ou demander à refaire |

![Qui utilise quoi](Schéma/Schema-Fenyx.png)

Pour le voir fonctionner : [la vidéo de démonstration](D%C3%A9mo%20vid%C3%A9o/Vid%C3%A9o%20d%C3%A9mo%20F%C3%A9nyx.mp4) (2 min 20, données fictives).

C'est un prototype étudiant : il tourne sur un ordinateur Windows, sans hébergement en ligne.

## Installer

Il faut Windows et [Python](https://www.python.org/downloads/) (développé et testé avec la version 3.13).

1. Ouvrir un terminal dans ce dossier et installer les bibliothèques :

   ```powershell
   python -m pip install pypdf pypdfium2 pillow fpdf2 segno pytesseract
   ```

   Pour lire les photos et les PDF scannés, installer aussi [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) en cochant la langue française. Sans lui, l'appli fonctionne, mais ne lit que les PDF qui contiennent du texte.

2. Dans `telecharger_factures.py`, remplacer la valeur de `ADRESSE` par l'adresse Gmail du sinistré.

3. Créer les deux icônes sur le Bureau :

   ```powershell
   python telecharger_factures.py --raccourci
   ```

   ```powershell
   python expert.py --raccourci
   ```

4. Pour chercher dans Gmail, le sinistré crée un [mot de passe d'application Google](https://myaccount.google.com/apppasswords) (la validation en deux étapes doit être activée). L'outil le demande à la première recherche. Il n'est jamais enregistré : il faut le redonner après chaque fermeture.

## Utiliser

Ouvrir les outils avec les icônes **Mes factures** et **Espace expert**. Ils s'affichent dans le navigateur.

1. **L'expert** dépose l'inventaire des biens (modèle MAIF rempli, en PDF). Le dossier se crée avec le nom et la liste des biens.
2. Il copie le lien du dossier et l'envoie au sinistré.
3. **Le sinistré** ouvre « Mes factures », puis le lien. Il voit les pièces demandées et son inventaire.
4. Il lance la recherche dans ses e-mails. L'outil garde les factures et écarte les devis, contrats, billets, etc.
5. Il confirme les factures proposées pour chaque bien et ajoute ses photos.
6. Il envoie ses justificatifs et les autres pièces à l'expert.
7. **L'expert** valide chaque pièce ou demande à la refaire, avec la raison. Le sinistré voit la réponse.

Sans lien avec un expert, le sinistré peut aussi envoyer son dossier par e-mail ou le télécharger en un seul PDF.

## Montrer la démo

Double-cliquer sur `Démo vidéo\Lancer la démo.cmd`. Les deux outils s'ouvrent avec des personnes et des factures inventées, et une fausse boîte Gmail. Les vrais dossiers ne sont pas touchés, et les vrais outils peuvent rester ouverts.

Dans la fenêtre noire, taper un numéro de 2 à 7 pour revenir au début d'une scène. Le détail est dans [Scénario.md](D%C3%A9mo%20vid%C3%A9o/Sc%C3%A9nario.md).

## Où sont les données

Les données sont sur le Bureau, hors de ce dossier :

| Dossier | Contenu |
|---|---|
| `Factures` | Factures rangées par catégorie, photos ajoutées, inventaire et dossier du sinistré |
| `Dossiers sinistrés` | Un dossier par assuré : pièces reçues et suivi |

- Rien n'est supprimé ni marqué comme lu dans Gmail.
- Les outils ne sont accessibles que depuis l'ordinateur. Deux options, à activer soi-même, les ouvrent au Wi-Fi : l'accès depuis un téléphone (sinistré) et les liens des dossiers (expert).
- Toute personne qui a le lien d'un dossier peut voir les pièces demandées et l'inventaire. L'expert peut couper ce lien.
- **Les données ne sont pas chiffrées.** Utiliser des dossiers fictifs pour les démonstrations.

## Ce qui est automatique, et ce qui ne l'est pas

- Le tri des factures, la lecture des montants et les rapprochements avec l'inventaire suivent des règles écrites dans le code. Ce sont des propositions : le sinistré confirme et vérifie les montants.
- Les photos et les PDF scannés sont lus par reconnaissance de caractères (OCR, Tesseract), dans `ia_documents.py`. Quand le sinistré envoie une pièce, l'espace expert affiche le type de document reconnu et un niveau de confiance, et signale un document qui ne correspond pas à la pièce demandée. Mesure sur 10 documents de test et choix techniques : [CARNET_DE_BORD.md](CARNET_DE_BORD.md).
- Un second avis de Gemini (Google) est prévu pour les documents incertains, seulement si la variable `GEMINI_API_KEY` est définie. La clé est gratuite sur aistudio.google.com. Sans clé, rien ne sort de l'ordinateur.
- La notification du sinistré, présente sur le schéma, **n'existe pas encore** : l'expert envoie le lien lui-même.

## Limites actuelles

- Windows et Gmail uniquement.
- Les deux outils communiquent sur le même ordinateur ou le même Wi-Fi. La liaison entre deux ordinateurs n'a pas encore été testée en conditions réelles.
- Seul le modèle d'inventaire de la MAIF est lu.
- La lecture des photos et des PDF scannés a été mesurée sur des documents fictifs propres, pas encore sur de vrais documents. L'écriture manuscrite n'est pas lue.
- La liste des pièces à fournir doit être validée par un expert.
- Un usage réel demanderait un hébergement sécurisé et un cadre RGPD.

## Les fichiers

| Fichier | Rôle |
|---|---|
| `telecharger_factures.py` | Lance « Mes factures » ; cherche et trie les factures de Gmail |
| `tableau_de_bord.py` | Serveur de « Mes factures » : dossier, montants, PDF, envoi, téléphone, lien avec l'expert |
| `modele_tableau_de_bord.html` | Page de « Mes factures » |
| `expert.py` | Lance « Espace expert » : dossiers, pièces, relances, liens |
| `modele_expert.html` | Page de « Espace expert » |
| `inventaire.py` | Lit l'inventaire des biens et propose les factures correspondantes |
| `categories.py` | Catégories de factures et mots qui servent à les reconnaître |
| `ia_documents.py` | Brique d'IA : lecture des photos et PDF scannés (OCR), type de pièce, confiance, montant et date |
| `evaluer.py` | Mesure la brique d'IA sur le jeu de test |
| `jeu_de_test\` | 10 documents fictifs, bonnes réponses et résultats |
| `CARNET_DE_BORD.md` | Choix techniques, résultats et erreurs de la brique d'IA |
| `pieces_a_fournir.csv` | Les 18 pièces du dossier après un incendie |
| `exemples_expert.py` | Dossiers d'exemple, à personnes inventées, de l'espace expert |
| `Démo vidéo\` | Version de démonstration, scénario et vidéos |
| `Schéma\` | Schéma du projet (draw.io et image) |

## Modifier

| Pour changer… | Modifier |
|---|---|
| Les pièces demandées | `pieces_a_fournir.csv`, avec Excel |
| Le classement d'un magasin | `categories.py` : ajouter son nom dans la bonne liste |
| Les objets reconnus dans les factures | `OBJETS`, dans `inventaire.py` |
| L'apparence | les deux fichiers `modele_….html`, puis recharger la page |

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

Remplacer l'adresse personnelle dans `ADRESSE` (`telecharger_factures.py`), et ne jamais joindre les dossiers `Factures` et `Dossiers sinistrés` du Bureau.
