import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import inspect
import platform
from importlib.metadata import version
import pickle
import random
import time
from pathlib import Path

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import (
    GridSearchCV, PredefinedSplit, StratifiedGroupKFold, learning_curve
)
from sklearn.neighbors import NearestCentroid
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import RobustScaler, StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score, auc, precision_recall_curve, precision_score,
    recall_score, f1_score, classification_report, confusion_matrix, roc_curve
)

RANDOM_STATE = 42
random.seed(RANDOM_STATE)
np.random.seed(RANDOM_STATE)
results_dir = Path("results/classification")
results_dir.mkdir(parents=True, exist_ok=True)
Path("models").mkdir(exist_ok=True)
(results_dir / "environment.txt").write_text(
    "Python " + platform.python_version() + "\n" +
    platform.platform() + "\n" +
    "\n".join(f"{name}=={version(name)}" for name in
                ["numpy", "pandas", "scikit-learn", "matplotlib", "seaborn"]),
    encoding="utf-8"
)

df = pd.read_csv("dataset/dataset.csv")

features = [
    "laplacian_var", "noise_std", "blockiness_score",
    "edge_density", "dct_zero_ratio"
]


required = features + ["image_id", "original_id", "split", "damage_type", "original_path"]
if df[required].isna().any().any():
    raise ValueError("Missing values in the prepared dataset")
if not np.isfinite(df[features].to_numpy(dtype=float)).all():
    raise ValueError("Non-finite features")
if df["image_id"].duplicated().any():
    raise ValueError("Duplicate image_id")
if set(df["split"]) != {"train", "val", "test"}:
    raise ValueError("Expected train, val and test splits")
if df.groupby("original_id")["split"].nunique().gt(1).any():
    raise ValueError("Original ID leakage between splits")
if df.groupby("original_path")["split"].nunique().gt(1).any():
    raise ValueError("Original path leakage between splits")

train_df = df[df["split"] == "train"].copy().reset_index(drop=True)
val_df = df[df["split"] == "val"].copy().reset_index(drop=True)
test_df = df[df["split"] == "test"].copy().reset_index(drop=True)

x_train = train_df[features]
y_train = train_df["damage_type"]
x_val = val_df[features]
y_val = val_df["damage_type"]
x_test = test_df[features]
y_test = test_df["damage_type"]
classes = sorted(y_train.unique())
if set(y_val) != set(classes) or set(y_test) != set(classes):
    raise ValueError("Each split must contain every damage class")

split_summary = df.groupby(["split", "damage_type"]).size().unstack(fill_value=0)
split_summary["originals"] = df.groupby("split")["original_id"].nunique()
split_summary.to_csv(results_dir / "split_summary.csv")
print(split_summary)

# 1. Rule-based baseline
def rule_baseline(row):
    if row["noise_std"] > 14:
        return "noise"
    elif row["laplacian_var"] < 150:
        return "blur"
    elif row["blockiness_score"] > 1.35:
        return "compression"
    else:
        return "clean"


def evaluate_model(name, y_true, y_pred):
    metrics = {
        "Model": name,
        "Accuracy": accuracy_score(y_true, y_pred),
        "Precision": precision_score(y_true, y_pred, average="macro", zero_division=0),
        "Recall": recall_score(y_true, y_pred, average="macro", zero_division=0),
        "Macro F1": f1_score(y_true, y_pred, average="macro", zero_division=0)
    }
    print(f"\n{name}")
    for key, value in metrics.items():
        if key != "Model":
            print(f"{key}: {value:.4f}")
    return metrics


# 2. Mean baseline (Nearest Centroid)
mean_model = Pipeline([
    ("imputer", SimpleImputer(strategy="median")),
    ("scaler", StandardScaler()),
    ("classifier", NearestCentroid())
])

# 3. Logistic Regression
baseline = Pipeline([
    ("imputer", SimpleImputer(strategy="median")),
    ("scaler", RobustScaler()),
    ("model", LogisticRegression(
        max_iter=2000, class_weight="balanced", random_state=RANDOM_STATE
    ))
])

# Existing validation set is used for model selection, not the test set.
x_search = pd.concat([x_train, x_val], ignore_index=True)
y_search = pd.concat([y_train, y_val], ignore_index=True)
validation_split = PredefinedSplit(
    np.concatenate([
        np.full(len(x_train), -1),
        np.zeros(len(x_val), dtype=int)
    ])
)

logistic_start = time.perf_counter()
logistic_search = GridSearchCV(
    baseline, {"model__C": [0.1, 1, 10]},
    cv=validation_split, scoring="f1_macro", refit=False, n_jobs=1
)
logistic_search.fit(x_search, y_search)
logistic_search_time = time.perf_counter() - logistic_start
logistic_results = pd.DataFrame(logistic_search.cv_results_)
logistic_results[[
    "param_model__C", "mean_test_score", "rank_test_score", "mean_fit_time"
]].rename(columns={"mean_test_score": "Validation Macro F1"}).to_csv(
    results_dir / "logistic_hyperparameters.csv", index=False
)
baseline.set_params(**logistic_search.best_params_)

# 4. Random Forest, same 18 combinations as in the original code.
param_grid_rf = {
    "n_estimators": [50, 100, 200],
    "max_depth": [None, 8, 12],
    "min_samples_split": [2, 5]
}

rf_start = time.perf_counter()
rf = GridSearchCV(
    estimator=RandomForestClassifier(random_state=RANDOM_STATE),
    param_grid=param_grid_rf,
    cv=validation_split, scoring="f1_macro", refit=False, n_jobs=1
)
rf.fit(x_search, y_search)
rf_search_time = time.perf_counter() - rf_start
rf_results = pd.DataFrame(rf.cv_results_)
rf_table = rf_results[[
    "param_n_estimators", "param_max_depth", "param_min_samples_split",
    "mean_test_score", "rank_test_score", "mean_fit_time"
]].copy()
rf_table["param_max_depth"] = rf_table["param_max_depth"].apply(
    lambda value: "None (unlimited)" if pd.isna(value) else str(value)
)
rf_table.rename(columns={"mean_test_score": "Validation Macro F1"}).to_csv(
    results_dir / "rf_hyperparameters.csv", index=False
)
print("RF Best Parameters:", rf.best_params_)
print("Logistic Best Parameters:", logistic_search.best_params_)
best_rf = RandomForestClassifier(random_state=RANDOM_STATE, **rf.best_params_)

# Grouped CV: an original and all its damaged variants stay in the same fold.
group_cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=RANDOM_STATE)
folds = list(group_cv.split(x_train, y_train, groups=train_df["original_id"]))
for train_idx, val_idx in folds:
    assert not set(train_df.iloc[train_idx]["original_id"]) & set(train_df.iloc[val_idx]["original_id"])

models = {
    "Rule-based": None,
    "Nearest Centroid": mean_model,
    "Logistic Regression": baseline,
    "Random Forest": best_rf
}
model_paths = {
    "Nearest Centroid": Path("models/nearest_centroid.pkl"),
    "Logistic Regression": Path("models/logistic_regression.pkl"),
    "Random Forest": Path("models/random_forest.pkl")
}
search_times = {
    "Rule-based": 0.0, "Nearest Centroid": 0.0,
    "Logistic Regression": logistic_search_time, "Random Forest": rf_search_time
}

fold_rows = []
for name, model in models.items():
    for fold_number, (train_idx, val_idx) in enumerate(folds, start=1):
        if model is None:
            pred = x_train.iloc[val_idx].apply(rule_baseline, axis=1)
        else:
            fold_model = clone(model)
            fold_model.fit(x_train.iloc[train_idx], y_train.iloc[train_idx])
            pred = fold_model.predict(x_train.iloc[val_idx])
        fold_rows.append({
            "Model": name, "Fold": fold_number,
            "Macro F1": f1_score(y_train.iloc[val_idx], pred, average="macro", zero_division=0)
        })

fold_results = pd.DataFrame(fold_rows)
fold_results.to_csv(results_dir / "group_cv_scores.csv", index=False)
fold_summary = fold_results.groupby("Model")["Macro F1"].agg(["mean", "std"])

# Fit final models on train only, evaluate val, then evaluate the untouched test set.
test_results = []
validation_results = []
test_predictions = test_df[["image_id", "original_id", "damage_type"]].copy()

for name, model in models.items():
    if model is not None:
        start = time.perf_counter()
        model.fit(x_train, y_train)
        training_time = time.perf_counter() - start
        with model_paths[name].open("wb") as file:
            pickle.dump(model, file)
        size = model_paths[name].stat().st_size
        size_kind = "pickle file"
        predict = model.predict
    else:
        training_time = 0.0
        size = len(inspect.getsource(rule_baseline).encode("utf-8"))
        size_kind = "rule source (not a model file)"
        predict = lambda x: x.apply(rule_baseline, axis=1)

    validation_results.append(evaluate_model(name + " (validation)", y_val, predict(x_val)))
    prediction = predict(x_test)
    metrics = evaluate_model(name + " (test)", y_test, prediction)

    # Mean wall-clock time for 30 separate, warmed-up, single-row calls.
    predict(x_test.iloc[[0]])
    start = time.perf_counter()
    for i in range(30):
        predict(x_test.iloc[[i % len(x_test)]])
    single_pred_ms = (time.perf_counter() - start) * 1000 / 30

    metrics["Model"] = name
    metrics["Training time (s)"] = training_time
    metrics["Hyperparameter search (s)"] = search_times[name]
    metrics["Single prediction (ms)"] = single_pred_ms
    metrics["Size (bytes)"] = size
    metrics["Size kind"] = size_kind
    metrics["CV F1 mean"] = fold_summary.loc[name, "mean"]
    metrics["CV F1 std"] = fold_summary.loc[name, "std"]
    test_results.append(metrics)
    test_predictions[name] = prediction
    report = classification_report(y_test, prediction, labels=classes,
                                   output_dict=True, zero_division=0)
    pd.DataFrame(report).transpose().to_csv(
        results_dir / (name.lower().replace(" ", "_") + "_classification_report.csv")
    )

results = pd.DataFrame(test_results)
results.to_csv(results_dir / "test_metrics.csv", index=False)
pd.DataFrame(validation_results).to_csv(results_dir / "validation_metrics.csv", index=False)
test_predictions.to_csv(results_dir / "test_predictions.csv", index=False)
print("\nFinal model comparison:\n", results.round(4).to_string(index=False))



sns.set_theme(style="whitegrid")

def save_plot(filename):
    plt.tight_layout()
    plt.savefig(results_dir / filename, dpi=160, bbox_inches="tight")
    plt.close()

# 1. Learning curve using group-aware folds.
sizes, train_scores, val_scores = learning_curve(
    best_rf, x_train, y_train, cv=folds,
    train_sizes=[0.2, 0.4, 0.6, 0.8, 1.0], scoring="f1_macro",
    shuffle=True, random_state=RANDOM_STATE, n_jobs=1
)
pd.DataFrame({
    "Train rows": sizes, "Train F1 mean": train_scores.mean(axis=1),
    "Validation F1 mean": val_scores.mean(axis=1), "Validation F1 std": val_scores.std(axis=1, ddof=1)
}).to_csv(results_dir / "learning_curve.csv", index=False)
plt.figure(figsize=(8, 5))
plt.plot(sizes, train_scores.mean(axis=1), "o-", label="Train")
plt.errorbar(sizes, val_scores.mean(axis=1), yerr=val_scores.std(axis=1, ddof=1),
             fmt="o-", capsize=4, label="Grouped validation")
plt.xlabel("Training rows")
plt.ylabel("Macro F1")
plt.title("Random Forest learning curve")
plt.legend()
save_plot("01_learning_curve.png")

# 2. Confusion matrix, final test predictions
y_pred_rf = test_predictions["Random Forest"]
cm = confusion_matrix(y_test, y_pred_rf, labels=classes)
plt.figure(figsize=(8, 6))
sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", xticklabels=classes, yticklabels=classes)
plt.title("Confusion matrix — Random Forest (test)")
plt.xlabel("Predicted class")
plt.ylabel("Actual class")
save_plot("02_confusion_matrix.png")

# 3–4. ROC and PR curves on the test set.
y_scores = best_rf.predict_proba(x_test)
roc_areas = {}
pr_areas = {}
plt.figure(figsize=(8, 6))
for i, class_name in enumerate(best_rf.classes_):
    binary = (y_test == class_name).astype(int)
    fpr, tpr, _ = roc_curve(binary, y_scores[:, i])
    roc_areas[class_name] = auc(fpr, tpr)
    plt.plot(fpr, tpr, label=f"{class_name} (AUC={roc_areas[class_name]:.3f})")
plt.plot([0, 1], [0, 1], "--", color="gray", label="Random")
plt.xlabel("False positive rate")
plt.ylabel("True positive rate")
plt.title("ROC — Random Forest (test, one-vs-rest)")
plt.legend(fontsize=8)
save_plot("03_roc.png")

plt.figure(figsize=(8, 6))
for i, class_name in enumerate(best_rf.classes_):
    binary = (y_test == class_name).astype(int)
    precision, recall, _ = precision_recall_curve(binary, y_scores[:, i])
    pr_areas[class_name] = auc(recall, precision)
    plt.plot(recall, precision, label=f"{class_name} (AUC={pr_areas[class_name]:.3f})")
plt.xlabel("Recall")
plt.ylabel("Precision")
plt.title("PR — Random Forest (test, one-vs-rest)")
plt.legend(fontsize=8)
save_plot("04_pr.png")
pd.DataFrame({"ROC AUC": roc_areas, "PR AUC": pr_areas}).to_csv(results_dir / "auc_by_class.csv")

# 5. Global feature importance 
importance = pd.Series(best_rf.feature_importances_, index=features).sort_values()
importance.to_csv(results_dir / "feature_importance.csv", header=["importance"])
plt.figure(figsize=(8, 4))
importance.plot.barh(color="#47856c")
plt.xlabel("Mean decrease in impurity")
plt.title("Random Forest feature importance")
save_plot("05_feature_importance.png")

# 6. Comparable mean and standard deviation of five grouped CV folds.
plt.figure(figsize=(9, 5))
names = list(models)
plt.bar(names, fold_summary.loc[names, "mean"], yerr=fold_summary.loc[names, "std"],
        capsize=5, color="#5083b1")
plt.ylabel("Macro F1 (mean ± SD)")
plt.title("Five grouped validation folds — model comparison")
plt.xticks(rotation=15, ha="right")
plt.ylim(0, 1.05)
save_plot("06_model_comparison.png")

# 7. Number of trees, holding the other selected parameters fixed.
depth = rf.best_params_["max_depth"]
depth_match = rf_results["param_max_depth"].isna() if depth is None else rf_results["param_max_depth"].eq(depth)
selected = rf_results[depth_match &
    rf_results["param_min_samples_split"].eq(rf.best_params_["min_samples_split"])
].sort_values("param_n_estimators")
plt.figure(figsize=(7, 4))
plt.plot(selected["param_n_estimators"].astype(int), selected["mean_test_score"], "o-")
plt.xticks(param_grid_rf["n_estimators"])
plt.xlabel("Number of trees")
plt.ylabel("Validation Macro F1")
plt.title(f"Tree count (depth={depth}, min split={rf.best_params_['min_samples_split']})")
save_plot("07_n_estimators.png")

# 8. Where errors occur: proportion of errors within each true damage class
errors = (y_pred_rf != y_test)
error_rates = pd.DataFrame({"damage_type": y_test, "error": errors}).groupby("damage_type")["error"].mean()
error_rates.to_csv(results_dir / "error_rate_by_class.csv", header=["error_rate"])
plt.figure(figsize=(8, 5))
(error_rates * 100).sort_values().plot.barh(color="#c47957")
plt.xlabel("Misclassified within class (%)")
plt.title("Random Forest errors by damage type (test)")
save_plot("08_errors_by_class.png")

# 9. Inspect the two globally most important features and mark errors.
top_two = importance.nlargest(2).index.tolist()
plt.figure(figsize=(8, 6))
sns.scatterplot(data=test_df, x=top_two[0], y=top_two[1], hue="damage_type", alpha=0.5, s=22)
plt.scatter(test_df.loc[errors, top_two[0]], test_df.loc[errors, top_two[1]],
            facecolors="none", edgecolors="black", marker="o", s=65, linewidths=1,
            label="Misclassified")
plt.title("Feature overlap and misclassified samples (test)")
plt.legend(fontsize=8)
save_plot("09_error_features.png")
print("\nDone:", results_dir)
