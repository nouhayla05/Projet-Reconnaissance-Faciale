"""Tests simples des métriques : python test_metrics.py"""
import metrics as M

T = [{"truth": "A", "best_id": "A", "best_d": 0.2, "second_d": 0.6},    # accepté, correct
     {"truth": "A", "best_id": "A", "best_d": 0.45, "second_d": 0.8},   # refusé au seuil 0.4
     {"truth": "A", "best_id": "B", "best_d": 0.2, "second_d": 0.6},    # mauvaise identité
     {"truth": "A", "best_id": "A", "best_d": 0.2, "second_d": 0.22},   # ambigu -> refusé (marge)
     {"truth": M.UNKNOWN, "best_id": "B", "best_d": 0.3, "second_d": 0.7},   # imposteur accepté
     {"truth": M.UNKNOWN, "best_id": "B", "best_d": 0.7, "second_d": 0.9}]   # imposteur refusé
s = M.summary(T, 0.4)
assert (s["TA"], s["FR"], s["MI"], s["FA"], s["TR"]) == (1, 2, 1, 1, 1), s
assert s["FAR"] == 0.5 and s["FRR"] == 0.5 and s["MIR"] == 0.25 and abs(s["precision"] - 1 / 3) < 1e-9
labels, m = M.confusion_matrix(T, 0.4, labels=["A", "B", M.UNKNOWN])
assert m.sum() == len(T) and m[0][0] == 1 and m[0][2] == 2 and m[0][1] == 1 and m[2][1] == 1
assert len(M.sweep(T)) == 51
print("OK")
