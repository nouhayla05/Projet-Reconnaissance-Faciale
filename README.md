# Contrôle d'assiduité par reconnaissance faciale
 
Application de bureau (Windows, Python/Tkinter) qui enregistre automatiquement la présence des
étudiants en début de cours, à partir d'une simple webcam. Tout fonctionne **en local, sans cloud**.
 
Projet de deuxième année du cycle d'ingénieur (ENSA Fès) : conception, collecte des données,
modèle de reconnaissance, interface, tests et éthique.
 
---
 
## 1. En bref
 
Chaque étudiant se place devant la webcam. Le système :
 
1. vérifie qu'il s'agit d'une **personne réelle** (3 actions aléatoires, puis un test de reflet
   d'écran contre les photos et les vidéos) ;
2. **identifie** la personne (MTCNN + FaceNet, comparaison avec la base des étudiants inscrits) ;
3. **enregistre** la présence dans un fichier CSV et met à jour le tableau en direct.
 
Si quelque chose ne marche pas, l'étudiant peut **prévenir l'enseignant** (bouton « J'ai un
problème »), et l'enseignant, seul, peut corriger les présences. Il est protégé par un code PIN.
 
| Pour l'étudiant | Pour l'enseignant |
|---|---|
| Démarrer / arrêter le contrôle | Tout ce que fait l'étudiant, plus : |
| Passer la vérification devant la caméra | Confirmer ou retirer une présence à la main |
| Voir le tableau des présences (lecture seule) | Traiter les problèmes signalés |
| Signaler un problème | Exporter le CSV de présence et le journal |
| Passer à la personne suivante | Lever le blocage anti-fraude, régler le seuil |
 
---
 
## 2. Fonctionnalités
 
**Reconnaissance et anti-fraude**
- Détection et recadrage du visage par **MTCNN**, vecteurs d'identité par **FaceNet** (512 dimensions),
  distance cosinus avec un seuil et une marge de sécurité.
- **Vivacité en deux étapes** : trois actions dans un ordre aléatoire (tourner la tête à gauche, à
  droite, cligner des yeux), puis un **reflet d'écran** : l'écran émet une séquence aléatoire de
  flashs rouge, vert, bleu, et le visage doit les refléter.
- **Blocage progressif** après trois échecs du reflet (30 s, 60 s, 120 s… 300 s au maximum).
- Contrôle de l'éclairage, un seul visage accepté, et vérification que c'est **la même personne**
  avant et après le défi.
 
**Suivi des présences**
- Tableau en direct (nom, prénom, statut, heure, mode) et compteurs (présents, absents, taux).
- **Sauvegarde automatique** du CSV à chaque changement, sans action de l'utilisateur.
- Pas de doublon : un étudiant déjà présent n'est pas recompté.
- Temps de reconnaissance affiché après chaque identification.
 
**Espace enseignant (code PIN)**
- Onglets **Présences**, **Problèmes**, **Journal des événements** et **Réglages**.
- Confirmation manuelle (avec motif) et retrait d'une présence.
- Export du CSV et du journal, réglage du seuil, levée du blocage.
- Verrouillage automatique après 60 s d'inactivité.
 
**Notifications**
- Bouton étudiant « J'ai un problème » et alertes automatiques du système.
- Barre d'alerte clignotante, bip sonore et compteur sur le bouton « Mode enseignant ».
 
**Traçabilité**
- Un **journal** horodaté de chaque tentative, de chaque action de l'enseignant et de chaque
  problème signalé. Aucune image n'est conservée.
 
---
 
## 3. Fonctionnement détaillé
 
### 3.1 Déroulement d'une vérification
 
```
Visage de face détecté
        │
        ▼
 ① 3 actions aléatoires ─────────► les étapes à venir restent masquées (« ??? »)
        │
        ▼
 ② Éclairage correct ? ──non──► conseil affiché à l'écran
        │ oui
        ▼
 ③ Reflet d'écran (~7 s, plein écran, flashs rouge/vert/bleu aléatoires)
        │                         jusqu'à 3 essais guidés, nouvelle séquence à chaque essai
        │ validé                  3 échecs ──► REJETÉ + blocage progressif
        ▼
 ④ MTCNN + FaceNet sur 3 images de face, moyennées
        │
        ▼
 ⑤ Décision finale
```
 
Les étapes ④ et ⑤ ne sont atteintes **que si les actions et le reflet sont validés** : une
personne dont la vivacité n'est pas confirmée n'est jamais marquée présente.
 
### 3.2 Décision finale
 
| Résultat | Signification | Effet |
|---|---|---|
| **PRÉSENT** | Personne réelle et identifiée | Présence enregistrée (mode « automatique ») |
| **NON RECONNU** | Personne réelle, mais absente de la base, ambiguë entre deux étudiants, ou visage différent pendant le défi | Aucune présence |
| **REJETÉ** | Vivacité non confirmée (reflet) | Aucune présence, blocage progressif |
 
**Règles d'identification** : le visage est comparé à **tous** les étudiants inscrits. Il est refusé si
le meilleur candidat est trop loin (distance ≥ seuil) ou trop proche du deuxième (écart < marge).
Les « inconnus » ne sont jamais enregistrés (ensemble fermé).
 
### 3.3 Paramètres du modèle (`live_auth.py`)
 
| Paramètre | Valeur | Rôle |
|---|---|---|
| `THRESHOLD` | 0,5 | Seuil de distance cosinus : au-delà, la personne est inconnue |
| `MATCH_MARGIN` | 0,05 | Écart minimal entre le meilleur et le deuxième étudiant |
| `N_ID_FRAMES` | 3 | Images de face moyennées pour l'identification |
| `SAME_PERSON_MAX` | 0,6 | Distance maximale entre le visage avant et après le défi |
| `MAX_REFLET_ATTEMPTS` | 3 | Essais guidés du reflet avant rejet |
| `LOCKOUT_BASE_SECONDS` | 30 | Premier blocage (doublé à chaque échec, 300 s au maximum) |
| `REFLET_MIN_RESP` | 0,01 | Réponse minimale du visage au reflet (1 %) |
| `REFLET_PREP_SECONDS` | 1,0 | Délai d'installation du plein écran avant le premier flash |
| `FRONTAL_WAIT_MAX` | 10 s | Attente maximale avant de recommencer |
| `RESULT_SECONDS` | 2,5 s | Durée d'affichage d'un résultat |
 
Le seuil se règle aussi pendant la séance dans l'espace enseignant (curseur de 0,30 à 0,80).
`REFLET_MIN_RESP` se calibre avec les valeurs enregistrées dans le journal (voir §10).
 
### 3.4 Alertes automatiques du système
 
| Situation | Alerte |
|---|---|
| Caméra introuvable ou déconnectée | Caméra |
| Erreur de chargement des modèles | Modèle de reconnaissance |
| Poste bloqué par l'anti-fraude | Blocage anti-fraude |
| 3 échecs de suite (non reconnu ou rejeté) | Échecs répétés |
 
Il n'y a qu'**une alerte ouverte par type** : si le problème se répète, un compteur « ×N »
s'incrémente. Le nombre d'échecs (`FAIL_ALERT`) se règle en haut de `app.py`.
 
---
 
## 4. Architecture
 
### 4.1 Fichiers du projet
 
```
projet/
├── app.py                  Interface (fenêtre principale = mode étudiant, plein écran du reflet)
├── teacher_panel.py        Espace enseignant : PIN, verrouillage, onglets, actions protégées
├── problems.py             Notifications : registre des problèmes (sans Tkinter)
├── attendance_store.py     Présences, CSV automatique, journal, export
├── roster.py               Liste de classe (identifiant → nom, prénom)
├── Security.py             Code PIN haché, essais limités (PinStore)
├── theme.py                Couleurs et styles de l'interface
├── auth_session.py         Logique de vérification sans fenêtre + thread webcam
│
├── live_auth.py            Version « ligne de commande » (fenêtre OpenCV) du modèle
├── liveness.py             3 actions : clignement, tête à gauche / à droite (MediaPipe FaceMesh)
├── antispoof.py            Reflet d'écran, qualité de l'éclairage, décision finale
├── detector.py             MTCNN : détection et recadrage du visage
├── embedder.py             FaceNet : vecteur d'identité (512 dimensions)
├── similarity.py           Distance cosinus
│
├── embeddings_database.npz Base des étudiants : un vecteur (512,) par identifiant
├── etudiants.csv           Liste de classe (LOCAL, jamais sur GitHub)
├── requirements.txt        Bibliothèques et versions exactes
├── lancer_controle.bat     Lancement par double-clic
├── exports/                CSV de présence et journal (créé automatiquement)
└── .code_enseignant.json   Empreinte du code PIN (créé automatiquement)
```
 
Les scripts de collecte, d'analyse de qualité et de comparaison (`collecte.py`,
`analyse_qualite.py`, `comparaison_etudiants.py`, `test_reconnaissance.py`) relèvent de la partie
données et évaluation du projet : l'application n'en a pas besoin pour fonctionner.
 
### 4.2 Organisation en couches
 
```
┌──────────────────────────────────────────────────────────────────┐
│ app.py            fenêtre, boutons, tableau, plein écran du reflet │
│ teacher_panel.py  espace enseignant, code PIN, tableaux de suivi   │
├──────────────────────────────────────────────────────────────────┤
│ problems.py   attendance_store.py   roster.py   Security.py        │  données
├──────────────────────────────────────────────────────────────────┤
│ auth_session.py   thread webcam + machine à états de la vérification│
├──────────────────────────────────────────────────────────────────┤
│ liveness.py   antispoof.py   detector.py   embedder.py   similarity.py │  modèle
└──────────────────────────────────────────────────────────────────┘
```
 
Principe de conception : **l'interface ne contient aucune logique de reconnaissance**. Elle affiche
ce que renvoie `auth_session` et enregistre les résultats. Le modèle (`liveness`, `antispoof`,
`detector`, `embedder`, `similarity`) est réutilisé tel quel, sans fenêtre ni état global :
`live_auth.py` reste utilisable seul en ligne de commande.
 
### 4.3 Technologies
 
| Rôle | Outil |
|---|---|
| Détection du visage | MTCNN (`facenet-pytorch`) |
| Identité du visage | FaceNet (`facenet-pytorch`, PyTorch) |
| Yeux et orientation de la tête | MediaPipe FaceMesh |
| Caméra, image | OpenCV, Pillow, NumPy |
| Interface | Tkinter / ttk |
| Stockage | CSV local (encodage UTF-8, séparateur « ; », lisible dans Excel) |
 
---
 
## 5. Installation
 
### 5.1 Prérequis
 
- **Windows** avec une **webcam**.
- **Python 3.10** (la version utilisée par le projet). Les bibliothèques de reconnaissance ne sont
  pas toutes compatibles avec les versions les plus récentes de Python : évitez 3.13 et au-delà.
- Tkinter, fourni avec l'installeur officiel de Python (option « tcl/tk and IDLE »).
 
### 5.2 Mise en place
 
Dans le dossier du projet :
 
```bat
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```
 
`requirements.txt` doit contenir **les versions exactes** qui fonctionnent chez vous, en
particulier **MediaPipe** (le code utilise `mp.solutions.face_mesh`, retiré des versions récentes),
OpenCV, PyTorch et `facenet-pytorch`. Pour le générer depuis un environnement qui marche :
 
```bat
pip freeze > requirements.txt
```
 
### 5.3 Lancement
 
```bat
python app.py
```
 
Options (toutes facultatives) :
 
| Option | Défaut | Rôle |
|---|---|---|
| `--library` | `embeddings_database.npz` | Base des embeddings |
| `--images` | `data\processed` | Images d'inscription, utilisées seulement si le `.npz` est absent |
| `--roster` | `etudiants.csv` | Liste de classe |
| `--out` | `exports` | Dossier des CSV générés |
| `--camera` | `0` | Indice de la webcam |
 
**Raccourci sur le bureau** : créez `lancer_controle.bat` dans le dossier du projet, puis un
raccourci vers ce fichier (clic droit, *Envoyer vers*, *Bureau*).
 
```bat
@echo off
cd /d "%~dp0"
venv\Scripts\python.exe app.py
if errorlevel 1 pause
```
 
Version en ligne de commande du modèle seul (sans interface) :
 
```bat
python live_auth.py data\processed
```
Touches : `r` recommencer, `d` valeurs techniques, `q` quitter.
 
---
 
## 6. Préparation des données
 
### 6.1 Base des étudiants inscrits
 
L'application charge directement `embeddings_database.npz`, ce qui rend le démarrage rapide.
Il contient une clé par étudiant (`ID001`, `ID002`…), chacune associée à un vecteur `float32` de
forme `(512,)`, **moyenne normalisée** des embeddings des images d'inscription.
 
Si le fichier est absent, l'application reconstruit la base à partir des images de
`data\processed\<IDENTIFIANT>\*.jpg` (plus lent). Recommandation du cahier des charges :
20 à 25 images par personne (poses, éclairages et expressions variés), et un **ensemble de test
séparé** (autre salle, autre moment), qui ne sert jamais à construire les embeddings.
 
### 6.2 Liste de classe `etudiants.csv`
 
Fichier **local**, qui ne sert qu'à l'**affichage** des noms. Il n'est jamais écrit dans les CSV de
présence.
 
```
identifiant;prenom;nom
ID001;Prénom;Nom
```
 
- Séparateur « ; » ou « , », ligne d'en-tête obligatoire, encodage UTF-8 ou Windows.
- Une colonne unique « nom » contenant « Prénom Nom » est aussi acceptée.
- Sans ce fichier, l'application fonctionne avec les identifiants seuls.
 
---
 
## 7. Utilisation
 
### 7.1 Ouverture d'une séance
 
1. Lancez l'application : une fenêtre demande le **nom de la séance** et la **confirmation du
   consentement écrit** des participants (case obligatoire).
2. Les modèles se chargent (le badge indique « Chargement des modèles… » puis « Prêt »).
3. Cliquez sur **Démarrer le contrôle** : la caméra s'ouvre.
 
### 7.2 Côté étudiant
 
1. Se placer de face devant la caméra.
2. Suivre les trois actions demandées (le texte indique l'action en cours, les suivantes restent
   masquées).
3. Regarder la caméra de face, immobile, pendant le test de reflet : l'écran passe en plein écran
   et clignote pendant environ sept secondes.
4. Le bandeau affiche le résultat : **PRÉSENT**, **NON RECONNU** ou **REJETÉ**, avec le temps de
   reconnaissance.
5. **Personne suivante** relance une nouvelle vérification.
 
Le **cadre de la caméra** change de couleur selon l'état (bleu : en cours, vert : présent, rouge :
échec, ambre : manuel), pour que le résultat se lise de loin.
 
**En cas de problème** : bouton **« J'ai un problème »**. L'étudiant choisit son nom (parmi les
absents), un motif et, s'il le souhaite, une précision de 120 caractères au plus. Sa demande ne le
marque **jamais** présent : seul l'enseignant décide.
 
### 7.3 Côté enseignant
 
Le bouton **« Mode enseignant »** demande le code PIN. **Au tout premier clic, l'enseignant crée son
code** (4 caractères minimum). L'espace enseignant se verrouille seul après 60 s d'inactivité, et
fermer sa fenêtre revient à se déconnecter.
 
| Onglet | Contenu |
|---|---|
| **Présences** | Une ligne par étudiant (statut, heure, mode, distance, motif, nombre d'événements), recherche, compteurs « dont N manuel(s) ». Boutons : *Marquer présent (manuel)*, *Retirer la présence*, *Exporter le CSV* |
| **Problèmes** | Signalements des étudiants et alertes du système, avec le contexte joint automatiquement. Boutons : *Marquer présent et clore*, *Marquer comme traité*, *Refuser*, *Lever le blocage…*, *Régler le seuil…* |
| **Journal des événements** | Tous les événements de la séance (ou de tout le fichier), filtrables par type et par texte, plus récents en haut. Bouton *Exporter le journal* |
| **Réglages** | Seuil de décision, affichage des noms, alerte sonore, levée du blocage anti-fraude |
 
**Confirmation manuelle** : le professeur vérifie la présence à l'oral, puis confirme en choisissant
un motif. La ligne est marquée « manuel » dans le CSV et le journal, ce qui permet de la distinguer
des présences automatiques.
 
### 7.4 Notifications
 
Quand un problème est signalé (par un étudiant ou par le système) :
 
- une **barre orange clignotante** apparaît sous l'en-tête (sans aucun nom : « 2 demande(s) en
  attente de traitement ») ;
- un **bip** retentit (désactivable dans les réglages) ;
- le bouton devient **« Mode enseignant (2) »**, et l'onglet **Problèmes** affiche le compteur.
 
Chaque signalement est accompagné d'un **diagnostic** rédigé automatiquement. Exemple :
`caméra active | seuil 0.50 | derniers échecs : NON RECONNU (distance 0.610), REJETE`.
Le professeur voit ainsi si le seuil est trop strict, si l'éclairage est en cause ou si la caméra
a un problème, sans interroger l'étudiant.
 
Règles : une seule demande ouverte par étudiant, 30 s avant de pouvoir en refaire une, au plus
50 demandes ouvertes. Quand l'enseignant clôt une demande, l'étudiant voit brièvement « traité »,
puis le message normal revient.
 
---
 
## 8. Fichiers produits
 
Tout est écrit dans `exports/`.
 
### 8.1 CSV de présence : `presence_<date>_<heure>_<séance>.csv`
 
Réécrit **à chaque changement** (sauvegarde automatique, sans code). Tous les étudiants y figurent,
« Absent » par défaut.
 
| Colonne | Contenu |
|---|---|
| `date` | AAAA-MM-JJ |
| `heure` | HH:MM:SS de la présence (vide si absent) |
| `identifiant` | Identifiant de l'étudiant (jamais le nom) |
| `statut` | Présent ou Absent |
| `mode` | `automatique` ou `manuel` |
| `distance` | Distance cosinus de l'identification (vide en mode manuel) |
 
### 8.2 Journal : `journal_tentatives.csv`
 
Une ligne par événement, ajoutée à la suite d'une séance à l'autre.
 
Colonnes : `horodatage`, `seance`, `issue`, `identifiant`, `distance`, `temps_reconnaissance_s`,
`temps_total_s`, `details`.
 
| Famille | Valeurs de `issue` |
|---|---|
| Vérifications | `PRESENT`, `DOUBLON`, `NON RECONNU`, `REJETE` |
| Actions de l'enseignant | `MANUEL`, `ANNULATION`, `DEBLOCAGE`, `EXPORT` |
| Accès enseignant | `PIN_DEFINI`, `ACCES_ENSEIGNANT`, `PIN_ECHEC`, `VERROUILLAGE`, `VERROUILLAGE_AUTO`, `ACCES_REFUSE` |
| Notifications | `PROBLEME_SIGNALE`, `PROBLEME_TRAITE`, `PROBLEME_REFUSE` |
 
Pour les calculs de performance (précision, FRR, temps de reconnaissance), filtrez sur
`PRESENT`, `NON RECONNU` et `REJETE`.
 
> Les cellules qui commencent par `=`, `+`, `-` ou `@` sont neutralisées par une apostrophe,
> pour qu'Excel ne les interprète pas comme des formules.
> Si Excel garde le fichier ouvert, la sauvegarde échoue et un message s'affiche en bas de
> la fenêtre : fermez le fichier dans Excel.
 
---
 
## 9. Sécurité, confidentialité et éthique
 
### 9.1 Données
 
- **Aucune image n'est enregistrée** pendant le contrôle. Seuls l'identifiant, l'heure, le statut,
  le mode et la distance sont conservés.
- Les CSV ne contiennent **que des identifiants** (anonymisation) ; les noms ne s'affichent qu'à
  l'écran, et l'enseignant peut les masquer.
- Le champ libre « Précision » d'un signalement peut contenir ce que l'étudiant y écrit : à rappeler
  aux utilisateurs.
- Le **consentement écrit** des participants est exigé avant la première séance (case à cocher à
  l'ouverture), ainsi que leur droit à l'effacement et la suppression des données après la
  démonstration.
 
### 9.2 Protéger le dépôt GitHub
 
Ces éléments sont **sensibles** et ne doivent jamais être publiés : images des étudiants,
embeddings, liste de classe, exports, empreinte du code. Ajoutez au `.gitignore` :
 
```
data/
exports/
etudiants.csv
.code_enseignant.json
*.npy
*.npz
__pycache__/
venv/
```
 
> `.gitignore` n'efface pas ce qui a déjà été poussé. Si des images ou des embeddings figurent dans
> l'historique, passez le dépôt en **privé** et nettoyez l'historique (par exemple avec
> `git filter-repo`) avant toute publication.
 
### 9.3 Contrôle d'accès de l'enseignant
 
- Le code PIN n'est **jamais stocké en clair** : seule son empreinte (PBKDF2-SHA256, 200 000
  itérations, sel aléatoire) est enregistrée dans `.code_enseignant.json`.
- **5 erreurs bloquent la saisie 5 minutes**. Le blocage est sauvegardé : redémarrer le programme
  ne remet pas le compteur à zéro.
- Chaque action sensible (confirmer, retirer, exporter, lever le blocage, régler le seuil, clore un
  problème) est protégée **dans la fonction elle-même**, pas seulement par le bouton : même appelée
  sans passer par l'interface, elle refuse de s'exécuter et inscrit `ACCES_REFUSE` au journal.
- Les boîtes de dialogue de l'espace enseignant en dépendent : elles disparaissent avec lui au
  verrouillage, donc rien ne reste ouvert quand le professeur s'absente.
- La sauvegarde automatique du CSV ne dépend pas du code : une séance ne perd jamais de données.
 
### 9.4 Limites de cette protection (à discuter dans le rapport)
 
- Le code PIN protège **en classe**, pas contre quelqu'un qui contrôle l'ordinateur : fermer le
  programme depuis Windows, ouvrir ou modifier un CSV à la main, ou supprimer
  `.code_enseignant.json` (le prochain clic sur « Mode enseignant » permettrait alors de définir un
  nouveau code). Utilisez un compte Windows limité pour les étudiants et réservez les droits de
  modification du dossier à l'enseignant.
- Un étudiant peut saisir cinq mauvais codes pour bloquer l'accès de l'enseignant pendant 5 minutes.
- Démarrer, arrêter et quitter le contrôle ne demandent pas le code : un étudiant peut interrompre
  une séance, sans pouvoir marquer de fausse présence. Les données déjà enregistrées sont conservées.
 
---
 
## 10. Réglages et calibrage
 
**Seuil de décision** : plus il est bas, plus le système est strict (moins de fausses acceptations,
plus de faux rejets). Valeur de départ : 0,5. Le choix final s'appuie sur la matrice de confusion
et la courbe ROC de la phase d'évaluation.
 
**Calibrer le test de reflet** : chaque vérification inscrit au journal (colonne `details`) une
ligne de la forme :
 
```
reflet 8/8 p=0.0003 rep=2.1% ret=0.12s
```
 
c'est-à-dire flashs correctement reflétés sur le total, valeur p du test statistique, réponse
moyenne du visage, et retard de la caméra. Si de vraies personnes sont rejetées par erreur, comparez
leur `rep` à `REFLET_MIN_RESP` (`live_auth.py`) et ajustez-le, puis refaites le test avec une photo
imprimée et une vidéo sur téléphone pour vérifier qu'elles restent bloquées. Le plein écran et un
bon éclairage de la pièce augmentent la lumière reçue par le visage.
 
---
 
## 11. Conformité au cahier des charges
 
| Exigence | Réalisation |
|---|---|
| Détection MTCNN et extraction FaceNet, déploiement local | Oui, sans cloud |
| Bouton « Démarrer le contrôle » (section 6.1) | Oui |
| Affichage des présences et absences en direct | Tableau et compteurs mis à jour en direct |
| Sauvegarde automatique en CSV (date, heure, identifiant, statut) | Oui, avec en plus `mode` et `distance` |
| Limites : ensemble fermé, un seul visage à la fois | Respectées |
| Détection de vivacité (photo ou vidéo bloquée) | **Plus poussée** que la différence de pixels sur 3 images demandée : actions aléatoires, reflet d'écran, blocage progressif |
| Mécanisme de secours : confirmation manuelle par l'enseignant | Oui, avec motif, mode « manuel » et journal |
| Interface Streamlit ou Tkinter (section 3.2) | Tkinter |
| Consentement, anonymisation, droit à l'effacement (section 7.1) | Case de consentement, identifiants seuls dans les CSV, aucune image |
| Temps de reconnaissance < 2 s | Mesuré après la vivacité et affiché à chaque identification |
| Pas d'images brutes ni d'embeddings sur un dépôt public (section 2.4) | Voir §9.2 |
 
**Variante documentée** : le cahier des charges décrit un seul enseignant qui clique sur
« Démarrer le contrôle ». L'application sépare deux niveaux d'accès (étudiant et enseignant avec
code), afin qu'un étudiant ne puisse pas valider la présence d'un autre pendant que le professeur est
absent.
 
---
 
## 12. Évaluation
 
Procédure du cahier des charges : 10 tentatives par étudiant en conditions réelles, matrice de
confusion, courbe ROC, mesure de la précision, de la FAR, de la FRR et du temps de reconnaissance,
puis tests d'usurpation (photo imprimée et photo sur téléphone).
 
Le **journal fournit** les distances, les temps de reconnaissance, la décision de chaque tentative
et les indicateurs du reflet : il sert de base aux calculs. Les résultats chiffrés figurent dans le
rapport d'évaluation du projet.
 
Précautions :
- Séparer strictement les images d'inscription et les images de test.
- Le journal n'enregistre pas **qui se trouvait réellement devant la caméra**. Pour calculer une
  FAR (acceptation d'un imposteur), il faut un protocole de test qui note l'identité réelle de
  chaque tentative.
 
---
 
## 13. Limites connues
 
- **Ensemble fermé** : seuls les étudiants inscrits sont reconnus, et un seul visage à la fois.
- **Durée** : une vérification complète (3 actions, environ 7 s de reflet, identification) prend
  de 15 à 20 s par étudiant, soit 8 à 10 minutes pour 30 étudiants. C'est le prix de la
  protection anti-fraude.
- **Conditions de prise de vue** : éclairage insuffisant, lunettes, profil prononcé ou webcam de
  mauvaise qualité peuvent provoquer des rejets ou des non-reconnaissances.
- **Reflet d'écran** : le test dépend de la luminosité de l'écran, de la distance et de la lumière
  de la pièce ; il demande un calibrage (§10).
- **Alertes locales** : la notification n'apparaît que sur l'écran du poste. Un professeur hors de
  la salle ne la voit pas.
- **Problèmes en mémoire** : la liste des problèmes est perdue si l'application se ferme ;
  les événements `PROBLEME_*` restent dans le journal.
- **Sécurité** : voir §9.4.
- **Plateforme** : testée sous Windows ; aucune version pour Raspberry Pi ou mobile.
 
---
 
## 14. Dépannage
 
| Symptôme | Cause probable et solution |
|---|---|
| `ModuleNotFoundError: mediapipe` ou erreur sur `mp.solutions` | Version de MediaPipe incompatible : installez celle de votre `requirements.txt` (`pip freeze` d'un poste qui marche) |
| `Error importing numpy` ou `numpy.core._multiarray_umath` introuvable | L'environnement virtuel ne correspond pas à la version de Python (paquets installés pour 3.10, mais `venv` reconstruit avec une autre version). Recréez le `venv` avec Python 3.10 |
| « Webcam introuvable » | Une autre application utilise la caméra, ou l'indice est faux : essayez `--camera 1` |
| La fenêtre ne s'ouvre pas, `No module named tkinter` | Réinstallez Python avec l'option « tcl/tk and IDLE » |
| « Sauvegarde impossible… » en bas de la fenêtre | Le CSV est ouvert dans Excel : fermez-le, la sauvegarde reprend au prochain changement |
| Le bouton « Mode enseignant » est grisé | Les modèles chargent encore : attendez le badge « Prêt » |
| Code PIN oublié | Supprimez `.code_enseignant.json` (dans le dossier du projet) et fermez l'application. Au prochain clic sur « Mode enseignant », un nouveau code est demandé. Voir les limites au §9.4 |
| Une vraie personne est rejetée au test de reflet | Améliorez l'éclairage et rapprochez-vous de l'écran, puis calibrez `REFLET_MIN_RESP` (§10) |
| Le poste est bloqué après des échecs | Attendre la fin du décompte, ou bouton *Lever le blocage anti-fraude* dans l'espace enseignant |
| Le démarrage est très lent | Le fichier `embeddings_database.npz` est absent : la base est reconstruite à partir des images |
 
---
 
## 15. Perspectives
 
- **Mode test** : indiquer l'identité réelle de la personne devant la caméra pour obtenir
  directement la matrice de confusion, la FAR et la FRR.
- **Alerte à distance** sur un second appareil du réseau local, pour un professeur qui circule dans
  la salle (en restant hors cloud).
- **Journal infalsifiable** : chaîner les lignes par empreintes pour détecter toute modification
  manuelle du fichier.
- **Chiffrement** des CSV et de la base d'embeddings.
- **Raspberry Pi 5 + caméra** (extension prévue par le cahier des charges), avec réduction de la
  fréquence d'images.
 
---
 
## 16. Équipe
 
*À compléter : noms des membres du groupe, rôles et encadrant.*
 