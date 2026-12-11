"""Score the model and the current flame rule against the labels in results.csv (needs scikit-learn)."""
from pathlib import Path
import pandas as pd
from sklearn.metrics import roc_auc_score

d = pd.read_csv(Path(__file__).parent / "results.csv")
TESTS = [("flames", "vlm_p_yes_flames_tight", .5), ("flames", "vlm_p_yes_flames_wide", .5), ("flames", "rule_hot_px", 1.5),
         ("smoke", "vlm_p_yes_smoke_tight", .5), ("smoke", "vlm_p_yes_smoke_wide", .5), ("smoke", "rule_hot_px", 1.5),
         ("hidden", "vlm_p_yes_hidden_wide", .5), ("hidden", "scl_cloud", .3)]
for what, col, cut in TESTS:
    x = d[d["label_" + what] != "unsure"]
    if what != "hidden":
        x = x[x["label_hidden"] == "no"]
    y, p = x["label_" + what] == "yes", x[col] > cut
    print(f"{what:7s} {col:26s} found {(y & p).sum():2d} of {y.sum():2d}, false alarms {(p & ~y).sum():3d} of {(~y).sum()}, AUC {roc_auc_score(y, x[col]):.2f}")
