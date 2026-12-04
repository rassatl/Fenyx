# Démo Fényx : la vidéo de deux minutes, et la version à jouer en direct

## Pour la présentation : la vidéo de deux minutes

Lance `Vidéo démo Fényx (2 minutes).mp4` en plein écran et parle par-dessus : elle n'a ni son ni sous-titres. Chaque texte est plus court que son passage : tu peux parler calmement et laisser des silences. Si tu prends du retard, saute la phrase en italique. Répète une ou deux fois avec la vidéo.

| Temps | À l'écran | À dire |
|---|---|---|
| 0:00 – 0:04 | Titre | « Voici Inès. Son studio a brûlé. » |
| 0:04 – 0:18 | **Expert** : la liste des dossiers, l'inventaire déposé, l'adresse e-mail, le dossier créé | « Son expert voit ses dossiers, les plus urgents en haut. Il dépose l'inventaire d'Inès : Fényx y lit 33 biens. Il ajoute son e-mail, et le dossier est créé. » |
| 0:18 – 0:28 | **Sinistré** : la connexion, puis les pièces demandées | « Inès se connecte avec cette même adresse. *Elle n'a rien à deviner :* elle voit les pièces que son expert attend. » |
| 0:28 – 0:40 | La recherche dans les e-mails, 11 factures trouvées | « Ses factures papier ont brûlé, mais beaucoup sont dans ses e-mails. Fényx les retrouve : onze factures. *Les contrats et les billets sont laissés de côté.* » |
| 0:40 – 0:51 | **Biens et factures** : « C'est la bonne », deux fois | « Pour chaque bien, il propose une facture. Le four ? Un clic, c'est confirmé. *Et pareil pour sa guitare.* » |
| 0:51 – 1:00 | **Mon dossier** : la photo du bureau brûlé | « Et quand il n'y a pas de facture ? Elle ajoute une photo, et dit de quel objet il s'agit. » |
| 1:00 – 1:08 | Le total, puis « Envoyer à mon expert » | « Le total se calcule tout seul. Elle envoie le tout à son expert, en un clic. » |
| 1:08 – 1:30 | **Expert** : pièce d'identité validée, faux RIB à refaire, photo marquée « Créé par une IA » | « Les documents arrivent déjà lus. La pièce d'identité est reconnue : l'expert valide. Ici, ce n'est pas un RIB, mais un relevé bancaire : il le redemande. Et cette photo porte la marque d'une IA. *Ce n'est pas une accusation :* c'est l'expert qui décide. » |
| 1:30 – 1:38 | **Biens et justificatifs** : l'œil ouvre la facture du vélo | « Pour chaque bien, il ouvre la preuve en un clic : ici, la facture du vélo. » |
| 1:38 – 1:55 | **Rapport** : rédigé, relu, créé en PDF | « Quand tout est validé, l'IA rédige un projet de rapport, sans le nom ni l'adresse d'Inès. L'expert relit et corrige : c'est lui qui a le dernier mot. Et voilà le rapport, prêt en PDF. » |
| 1:55 – 2:00 | Écran de fin | « Fényx : moins de papiers, moins de relances. » |

Si la vidéo ne se lance pas, joue les scènes ci-dessous en direct.

---

## Pour jouer la démo en direct

Durée visée : environ 2 min 40.

**Avant de commencer** : double-clique sur `Lancer la démo.cmd` et laisse la fenêtre noire ouverte, hors de l'image. Dans cette fenêtre, tape le numéro d'une scène puis Entrée : les deux outils reviennent au début de cette scène, et la bonne page s'ouvre. Filme toujours la page qui vient de s'ouvrir et ferme les anciens onglets.

Les fichiers à utiliser sont dans le dossier `À déposer`.

Pour la scène 6, Tesseract doit être installé avec le français (voir le README) : c'est lui qui lit la photo et le scan. S'il manque, la fenêtre noire le signale.

---

## Scène 1 : introduction (15 s)

**À l'écran** : le schéma `Schema-Fenyx.png`, en plein écran.

**À dire** : « Après un incendie, il faut prouver tout ce qu'on a perdu. Le sinistré cherche ses factures, l'expert court après les pièces. Fényx relie les deux, avec un outil pour chacun. »

## Scène 2 : l'expert crée le dossier (30 s) – bandeau vert « Côté expert »

**À faire**
1. Montre la liste des dossiers une ou deux secondes.
2. Clique sur **Créer un dossier depuis un PDF** et choisis `Inventaire Inès M.pdf`.
3. Remplis l'adresse e-mail `ines.m@example.com`, le numéro de sinistre `DEMO-2026-01` et la date de l'incendie, puis **Créer le dossier**.

**À dire** : « L'expert voit tous ses dossiers, les plus urgents en haut. Pour en créer un, il dépose l'inventaire des biens : le nom et les 33 biens sont déjà remplis. Il ajoute l'adresse e-mail d'Inès, et c'est tout. Il n'a aucun lien à envoyer. »

## Scène 3 : le sinistré se connecte (20 s) – bandeau bleu « Côté sinistré »

**À faire**
1. Tape `ines.m@example.com`, puis **Continuer**.
2. Ouvre le menu **Mon dossier**.
3. Descends doucement dans la liste « Demandé par votre expert ».

**À dire** : « Inès se connecte avec son adresse e-mail. Son dossier est déjà là, avec les pièces que son expert attend et son inventaire. »

## Scène 4 : les factures et la photo (45 s) – bandeau bleu

**À faire**
1. Menu **Biens et factures**, puis le bouton pour chercher dans les e-mails.
2. Garde **2 ans** et clique sur **Lancer la recherche**. Attends la fin : environ 8 secondes.
3. Clique sur **Voir mes factures**, puis sur l'onglet **Mes biens**.
4. Clique sur **C'est la bonne** pour trois ou quatre biens.
5. Menu **Mon dossier**, **Choisir des photos ou des fichiers** : prends `Photo du bureau brûlé.jpg`. Une fenêtre montre la photo : écris « Bureau et ordinateur » dans « Quel objet ? », puis **Ajouter à mon dossier**. La ligne ajoutée est encadrée en vert.

**À dire** : « L'outil parcourt sa boîte mail et ne garde que les factures : 11 trouvées, et les devis ou les billets de train sont laissés de côté. Il propose ensuite une facture pour chaque bien de l'inventaire. Inès n'a qu'à confirmer. Pour le reste, elle ajoute une photo. »

## Scène 5 : le sinistré envoie son dossier (10 s) – bandeau bleu

**À faire** : en bas de **Mon dossier**, à côté du total, clique sur **Envoyer à mon expert**, puis accepte.

**À dire** : « En un clic, tout part chez son expert. »

## Scène 6 : l'IA lit les pièces, l'expert répond (45 s) – bandeau vert, puis bleu

**À faire**
1. Montre la pièce d'identité : c'est une photo, et l'étiquette verte indique « Pièce d'identité (100 %) ». Clique sur l'œil pour l'ouvrir par-dessus la page, puis sur **Valider la pièce**.
2. Montre le RIB : l'étiquette rouge indique « Ressemble à : Relevé bancaire (100 %) ». Inès s'est trompée de document.
3. Clique sur **À refaire**, écris « C'est un relevé de compte, pas un RIB », puis **Enregistrer**.
4. Descends jusqu'à « Photos des biens avant le sinistre » : l'étiquette violette indique « Créé par une IA : ChatGPT ». Clique dessus, montre l'explication, puis ferme.
5. Ouvre `http://127.0.0.1:8770/#dossier` : le RIB affiche « À renvoyer : C'est un relevé de compte, pas un RIB ».

**À dire** : « L'expert reçoit les pièces, déjà rangées. Fényx a lu chaque document, même une photo ou un scan. Ici, la carte d'identité est reconnue. Mais à la place du RIB, Inès a envoyé un relevé de compte : l'expert est prévenu. C'est lui qui décide : il demande à refaire, et Inès le voit aussitôt. Et si un fichier porte la marque d'une IA, comme cette photo, Fényx le signale. C'est une information, pas une accusation. Fényx : moins de papiers, moins de relances, un dossier complet plus vite. »

## Scène 7 (facultative) : l'expert génère le rapport (30 s) – bandeau vert

Il faut Internet et une clé Gemini. Fais un essai avant de passer devant le jury.

**À faire**
1. Le dossier d'Inès est complet. Dans « Avancement du dossier », clique sur **Générer le rapport**, colle ta clé la première fois (hors caméra), puis **Générer le rapport**.
2. Montre le texte proposé, corrige une phrase, puis clique sur **Créer le PDF**.
3. Clique sur **Voir le rapport**.

**À dire** : « Le dossier est complet : Gemini rédige un projet de rapport. Les chiffres viennent de l'outil, pas de l'IA, et les données personnelles sont masquées avant l'envoi. L'expert relit, corrige, et le rapport est prêt. »

---

## À savoir

- La mention « Démonstration : données fictives » reste affichée en bas à droite de chaque page : garde-la dans l'image.
- La boîte Gmail est simulée. Le tri des factures, lui, est fait par le vrai programme.
- La notification automatique du schéma n'existe pas encore : Inès doit savoir qu'elle peut se connecter (par exemple, l'expert l'appelle).
- La vidéo de deux minutes est presque à vitesse réelle. Seules les attentes (recherche d'e-mails, envoi, rédaction du rapport) sont accélérées. Elle ne montre pas tout : Inès confirme deux factures à l'écran, les autres le sont déjà au moment de l'envoi, et les autres pièces sont déjà chez l'expert. Le dossier est complet quand le rapport commence. Le texte du rapport est une vraie réponse de Gemini, enregistrée lors d'un essai et rejouée pendant le tournage. Les PDF et la fenêtre de confirmation du navigateur, qui ne se filment pas, y sont affichés en images, avec leur vrai contenu.
- Le pourcentage n'est pas une probabilité : c'est un indice de confiance, expliqué dans `CARNET_DE_BORD.md`.
- `Bureau avant l'incendie.jpg` est un dessin fait par le programme. Son étiquette « ChatGPT » a été fabriquée pour la démo : si le jury demande, dis-le. Fényx repère les marques laissées dans le fichier, pas toutes les images d'IA : une capture d'écran n'a plus de marque.
- La photo fournie est un dessin. Pour mieux faire, remplace `Photo du bureau brûlé.jpg` par une vraie photo portant le même nom.
