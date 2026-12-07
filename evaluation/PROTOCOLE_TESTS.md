# Protocole de tests — Semaine 5

Objectif : 10 tentatives par étudiant en conditions réelles, métriques, ROC (seuil 0,3 à 0,8), anti-usurpation à 100 %.
Tout se lance depuis le dossier `evaluation/`. Le rapport est régénéré à la fin par `python evaluate.py`.

## 0. Installation

`pip install -r ../requirements.txt` (facenet-pytorch télécharge ~110 Mo de poids au premier lancement).

## 1. Ingénieur tests & éthique : essais caméra

Avant tout : informer chaque étudiant, obtenir son accord, ne conserver ni image ni nom (seuls les identifiants et distances sont écrits).

Pour chaque étudiant (7 × 10 essais) :

```
python eval_live.py --etudiant ID001 --essais 10 --condition normal
```

ESPACE lance un essai (3 images, comme l'application). Varier les conditions sur les 10 essais, une valeur par commande :
`normal`, `faible_lumiere`, `contre_jour`, `lunettes`, `profil`, `loin`.

Imposteurs (une personne NON inscrite, ou un étudiant dont l'identifiant a été retiré de la bibliothèque) :

```
python eval_live.py --inconnu --essais 10
```

Sans imposteurs réels, le FAR en caméra n'est pas mesurable : le rapport garde alors la méthode hors-ligne.

## 2. Calcul des métriques

`python evaluate.py` : dès que `resultats/essais_live.csv` existe, les métriques, la matrice et la ROC sont calculées sur les essais caméra (`--sans-camera` pour revenir aux essais hors-ligne).

## 3. Ingénieur modèle : seuil

Lire `resultats/far_frr.png` et `metriques_par_seuil.csv`. Le seuil proposé respecte `--far-max` (1 % par défaut). Si le FRR caméra est élevé, relancer avec un autre `--far-max`, puis reporter le seuil dans `THRESHOLD` de `live_auth.py` (et dans `app.py` s'il y est dupliqué).

## 4. Anti-usurpation (photo imprimée + photo sur téléphone)

Lancer l'application, présenter l'attaque à la caméra, puis noter le résultat affiché :

```
python eval_antispoof.py noter
python eval_antispoof.py resume
```

Faire au moins 10 essais par attaque (photo imprimée, photo sur téléphone, vidéo sur téléphone). Blocage = REJETE ou NON RECONNU. Un seul PRESENT = objectif de 100 % non atteint : joindre la capture et le commentaire au rapport.

## 5. Ingénieur données : cas d'échec

Dans `essais_live.csv`, filtrer par `condition` les essais refusés ou mal identifiés, noter lumière, lunettes, profil, et proposer des images d'inscription supplémentaires pour ces cas.

## 6. Chef de projet + interface

Reprendre les 4 graphiques de `resultats/` et le rapport `resultats/rapport_evaluation.md` pour la présentation.
