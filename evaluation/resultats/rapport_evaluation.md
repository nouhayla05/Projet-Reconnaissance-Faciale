# Rapport d'évaluation — Semaine 5

Projet : Système de contrôle d'assiduité par reconnaissance faciale (FaceNet + MTCNN, distance cosinus).
Branche : `semaine5-evaluation`. Reproduction : `python evaluation/evaluate.py`.

## 1. Résumé

| | Seuil actuel du code (0.5) | Seuil retenu (0.31) |
|---|---|---|
| FAR | 49.4 % | 0.6 % |
| FRR | 0.0 % | 0.0 % |
| Erreurs d'identité | 0.0 % | 0.0 % |
| Précision | 66.9 % | 99.4 % |
| Exactitude | 75.3 % | 99.7 % |

Source des métriques : essais hors-ligne (leave-one-out) (172 essais légitimes, 172 essais imposteurs).
Aire sous la courbe ROC : 0.997. Taux d'égalité des erreurs : 0.3 % au seuil 0.30.

**Seuil final proposé : 0.31** (provisoire tant que les essais caméra ne l'ont pas confirmé) (FAR toléré ≤ 1.0 %, puis plus faible taux de refus légitimes, médian du palier).

## 2. Méthode

- Bibliothèque : embedding moyen normalisé par étudiant (7 étudiants, 512 dimensions).
- Décision identique à `live_auth.strict_identify` : distance minimale < seuil **et** écart au 2e étudiant ≥ 0.05.
- Essais légitimes : chaque embedding est comparé à une bibliothèque calculée sans lui (leave-one-out).
- Essais imposteurs : chaque étudiant est retiré de la bibliothèque puis présenté comme personne inconnue.
- FAR = imposteurs acceptés / imposteurs. FRR = légitimes refusés / légitimes. Erreurs d'identité = légitimes acceptés sous un autre identifiant. Précision = identifications correctes / identifications acceptées.

## 3. Métriques par seuil (0,3 à 0,8)

| Seuil | FAR | FRR | Erreurs d'identité | Précision | Exactitude |
|---|---|---|---|---|---|
| 0.30 | 0.6 % | 0.0 % | 0.0 % | 99.4 % | 99.7 % |
| 0.35 | 9.3 % | 0.0 % | 0.0 % | 91.5 % | 95.3 % |
| 0.40 | 31.4 % | 0.0 % | 0.0 % | 76.1 % | 84.3 % |
| 0.45 | 42.4 % | 0.0 % | 0.0 % | 70.2 % | 78.8 % |
| 0.50 | 49.4 % | 0.0 % | 0.0 % | 66.9 % | 75.3 % |
| 0.55 | 49.4 % | 0.0 % | 0.0 % | 66.9 % | 75.3 % |
| 0.60 | 49.4 % | 0.0 % | 0.0 % | 66.9 % | 75.3 % |
| 0.65 | 49.4 % | 0.0 % | 0.0 % | 66.9 % | 75.3 % |
| 0.70 | 49.4 % | 0.0 % | 0.0 % | 66.9 % | 75.3 % |
| 0.75 | 49.4 % | 0.0 % | 0.0 % | 66.9 % | 75.3 % |
| 0.80 | 49.4 % | 0.0 % | 0.0 % | 66.9 % | 75.3 % |

Détail au pas de 0,01 : `resultats/metriques_par_seuil.csv`.

![FAR et FRR](resultats/far_frr.png)

![Distributions](resultats/distributions.png)

Distances légitimes : médiane 0.030, maximum 0.256.
Distances imposteurs : minimum 0.236, médiane 0.399.

## 4. Matrice de confusion (seuil 0.31)

![Matrice de confusion](resultats/matrice_confusion.png)

Données : `resultats/matrice_confusion.csv`. Confusions entre étudiants inscrits : aucune.

## 5. Courbe ROC

![ROC](resultats/roc.png)

## 6. Temps de reconnaissance (journal des séances réelles)

| Issue | Essais | Reconnaissance (moy.) | Médiane | Max | Parcours complet (moy.) |
|---|---|---|---|---|---|
| PRESENT | 12 | 1.31 s | 1.21 s | 2.24 s | 20.2 s |
| NON RECONNU | 6 | 2.00 s | 0.78 s | 8.06 s | 31.3 s |

Le temps de reconnaissance couvre MTCNN + FaceNet + comparaison ; le parcours complet inclut les défis de vivacité et de reflet.

## 7. Anti-usurpation

### Simulation du défi de reflet (1000 essais par source)

| Source simulée | Acceptés |
|---|---|
| Visage réel (reflet présent) | 1000 / 1000 |
| Photo / écran qui ne réagit pas | 0 / 1000 |
| Photo + lumière ambiante variable | 0 / 1000 |
| Vidéo avec ses propres flashs | 0 / 1000 |

Une source qui ne réagit pas aux flashs passe avec une probabilité théorique ≤ 0,2 % (`alpha`) : la garantie est statistique, pas absolue.

### Essais réels (photo imprimée, photo sur téléphone)

> **À réaliser** : aucun essai réel enregistré (voir PROTOCOLE_TESTS.md, étape 4).

Objectif du cahier des charges : blocage à 100 %.

## 8. Limites

- Les images d'inscription viennent de sessions de capture proches : les distances légitimes sont **optimistes**. Les essais caméra (10 par étudiant, éclairages variés, lunettes, profil) doivent confirmer le seuil.
- Seulement 7 identités : le FAR imposteur repose sur peu de personnes différentes.
- La simulation de reflet valide la logique statistique, pas le comportement d'un vrai écran et d'une vraie caméra.

## 9. Reste à faire

Voir `evaluation/PROTOCOLE_TESTS.md` : essais caméra, essais anti-usurpation réels, puis relancer `python evaluation/evaluate.py` pour régénérer ce rapport.
