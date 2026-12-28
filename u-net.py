import os
os.environ["TF_ENABLE_ONEDNN_OPTS"] = "0"

import time
import platform
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from PIL import Image
import tensorflow as tf
from tensorflow.keras.layers import Conv2D, Conv2DTranspose, Input, MaxPooling2D, concatenate
from tensorflow.keras.models import Model, load_model
from tensorflow.keras.optimizers import Adam
from skimage.metrics import peak_signal_noise_ratio, structural_similarity
from tensorflow.keras.callbacks import EarlyStopping, ReduceLROnPlateau

RANDOM_STATE = 42
tf.keras.utils.set_random_seed(RANDOM_STATE)
tf.config.experimental.enable_op_determinism()

results_dir = Path("results/restoration")
results_dir.mkdir(parents=True, exist_ok=True)
Path("models").mkdir(exist_ok=True)
model_path = Path("models/unet_restoration.keras")
(results_dir / "environment.txt").write_text(
    "Python " + platform.python_version() + "\n" +
    platform.platform() + "\n" +
    "\n".join(f"{name}: {getattr(module, '__version__', 'unknown')}" for name, module in
                [("tensorflow", tf), ("numpy", np), ("pandas", pd)]),
    encoding="utf-8"
)

df = pd.read_csv("dataset/dataset.csv")
if df.groupby("original_id")["split"].nunique().gt(1).any():
    raise ValueError("Original ID leakage between splits")
if df.groupby("original_path")["split"].nunique().gt(1).any():
    raise ValueError("Original path leakage between splits")

train_df = df[
    (df["split"] == "train") &
    (df["damage_type"] != "clean")
].copy().reset_index(drop=True)

val_df = df[
    (df["split"] == "val") &
    (df["damage_type"] != "clean")
].copy().reset_index(drop=True)


DAMAGE_TYPES = ["blur", "compression", "cropping", "missing_blocks", "noise"]


def load_images(dataframe, conditioned=True):
    x = []
    y = []

    for _, row in dataframe.iterrows():
        damaged = np.array(Image.open(row["image_path"]).convert("RGB"))
        original = np.array(Image.open(row["original_path"]).convert("RGB"))
        if damaged.shape != (32, 32, 3) or original.shape != (32, 32, 3):
            raise ValueError(f"Expected 32x32 RGB image: {row['image_path']}")

        damaged = damaged.astype(np.float32) / 255.0

        if conditioned:
            damage_channels = np.zeros((32, 32, len(DAMAGE_TYPES)), dtype=np.float32)
            damage_channels[:, :, DAMAGE_TYPES.index(row["damage_type"])] = 1.0
            damaged = np.concatenate([damaged, damage_channels], axis=-1)

        x.append(damaged)
        y.append(original.astype(np.float32) / 255.0)

    return np.array(x, dtype=np.float32), np.array(y, dtype=np.float32)


x_train, y_train = load_images(train_df)
x_val, y_val = load_images(val_df)


def unet_restoration(input_shape=(32, 32, 8)):
    inputs = Input(input_shape)

    # Encoder
    conv1 = Conv2D(32, (3, 3), activation='relu', padding='same')(inputs)
    conv1 = Conv2D(32, (3, 3), activation='relu', padding='same')(conv1)
    pool1 = MaxPooling2D((2, 2))(conv1)

    conv2 = Conv2D(64, (3, 3), activation='relu', padding='same')(pool1)
    conv2 = Conv2D(64, (3, 3), activation='relu', padding='same')(conv2)
    pool2 = MaxPooling2D((2, 2))(conv2)

    conv3 = Conv2D(128, (3, 3), activation='relu', padding='same')(pool2)
    conv3 = Conv2D(128, (3, 3), activation='relu', padding='same')(conv3)

    # Decoder
    up1 = Conv2DTranspose(64, (2, 2), strides=(2, 2), padding='same')(conv3)
    up1 = concatenate([up1, conv2])
    conv4 = Conv2D(64, (3, 3), activation='relu', padding='same')(up1)
    conv4 = Conv2D(64, (3, 3), activation='relu', padding='same')(conv4)

    up2 = Conv2DTranspose(32, (2, 2), strides=(2, 2), padding='same')(conv4)
    up2 = concatenate([up2, conv1])
    conv5 = Conv2D(32, (3, 3), activation='relu', padding='same')(up2)
    conv5 = Conv2D(32, (3, 3), activation='relu', padding='same')(conv5)

    # Output layer
    outputs = Conv2D(3, (1, 1), activation='sigmoid')(conv5)

    return Model(inputs=inputs, outputs=outputs)

def combined_loss(y_true, y_pred):
    mae = tf.reduce_mean(tf.abs(y_true - y_pred), axis=(1, 2, 3))

    ssim = tf.image.ssim(y_true, y_pred, max_val=1.0)

    return 0.8 * mae + 0.2 * (1 - ssim)


learning_rates = [0.001, 0.0003, 0.0001]
epochs = 25
batch_size = 64
search_results = []
history_rows = []
best_val_loss = float("inf")
best_lr = None
best_training_time = None
best_history = None
search_start = time.perf_counter()

for lr in learning_rates:
    tf.keras.backend.clear_session()
    tf.keras.utils.set_random_seed(RANDOM_STATE)
    model = unet_restoration(input_shape=(32, 32, 8))
    model.compile(optimizer=Adam(learning_rate=lr), loss=combined_loss)

    callbacks = [
        EarlyStopping(
            monitor="val_loss",
            patience=7,
            restore_best_weights=True
        ),
        ReduceLROnPlateau(
            monitor="val_loss",
            factor=0.5,
            patience=3,
            min_lr=0.00001
        )
    ]

    start = time.perf_counter()
    history = model.fit(
        x_train, y_train,
        validation_data=(x_val, y_val),
        epochs=epochs, batch_size=batch_size,
        callbacks=callbacks
    )
    training_time = time.perf_counter() - start
    best_epoch = int(np.argmin(history.history["val_loss"])) + 1
    val_loss = float(history.history["val_loss"][best_epoch - 1])
    search_results.append({
        "learning_rate": lr, "epochs": len(history.history["loss"]), "batch_size": batch_size,
        "best_epoch": best_epoch, "best_val_combined_loss": val_loss, "training_time_s": training_time
    })

    for epoch, (loss, val) in enumerate(
        zip(history.history["loss"], history.history["val_loss"]), start=1
    ):
        history_rows.append({"learning_rate": lr, "epoch": epoch,
                             "loss": loss, "val_loss": val})


    if val_loss < best_val_loss:
        best_val_loss = val_loss
        best_lr = lr
        best_training_time = training_time
        best_history = history.history
        model.save(model_path)

search_time = time.perf_counter() - search_start
pd.DataFrame(search_results).to_csv(results_dir / "unet_hyperparameters.csv", index=False)
pd.DataFrame(history_rows).to_csv(results_dir / "training_history.csv", index=False)
if best_lr is None:
    raise RuntimeError("Training failed to produce a finite validation loss")
print("Best learning rate:", best_lr)

model = load_model(model_path, compile=False)

# Per-class validation quality, based on known damage labels.
val_pred = model.predict(x_val, batch_size=batch_size, verbose=0)
val_pred = np.rint(np.clip(val_pred, 0.0, 1.0) * 255).astype(np.uint8).astype(np.float32) / 255.0
val_rows = []
for i in range(len(x_val)):
    original = y_val[i]
    damaged = x_val[i, :, :, :3]
    restored = val_pred[i]
    val_rows.append({
        "damage_type": val_df.iloc[i]["damage_type"],
        "MAE_before": np.mean(np.abs(original - damaged)),
        "MAE_after": np.mean(np.abs(original - restored)),
        "PSNR_before": peak_signal_noise_ratio(original, damaged, data_range=1.0),
        "PSNR_after": peak_signal_noise_ratio(original, restored, data_range=1.0),
        "SSIM_before": structural_similarity(original, damaged, channel_axis=2, data_range=1.0),
        "SSIM_after": structural_similarity(original, restored, channel_axis=2, data_range=1.0)
    })
val_summary = pd.DataFrame(val_rows).replace(np.inf, np.nan).groupby("damage_type").mean()
val_summary.to_csv(results_dir / "validation_metrics_by_damage_type.csv")
print("\nValidation Results by Damage Type:\n", val_summary.round(4))

# TEST EVALUATION: known damage labels, not Random Forest predictions.
# The test set has already been inspected; this comparison is exploratory.
test_df = df[
    (df["split"] == "test") &
    (df["damage_type"] != "clean")
].copy().reset_index(drop=True)

x_test_original, y_test = load_images(test_df, conditioned=False)
x_test, _ = load_images(test_df)
y_pred = model.predict(x_test, batch_size=batch_size, verbose=0)

y_pred = np.rint(np.clip(y_pred, 0.0, 1.0) * 255).astype(np.uint8).astype(np.float32) / 255.0

mae_before = []
mae_after = []
psnr_before = []
psnr_after = []
ssim_before = []
ssim_after = []

for i in range(len(x_test)):
    original = y_test[i]
    damaged = x_test_original[i]
    restored = y_pred[i]

    mae_before.append(np.mean(np.abs(original - damaged)))
    mae_after.append(np.mean(np.abs(original - restored)))

    # PSNR is mathematically infinite for identical pixel arrays.
    psnr_before.append(float("inf") if np.array_equal(original, damaged)
                       else peak_signal_noise_ratio(original, damaged, data_range=1.0))
    psnr_after.append(float("inf") if np.array_equal(original, restored)
                      else peak_signal_noise_ratio(original, restored, data_range=1.0))

    ssim_before.append(structural_similarity(original, damaged, channel_axis=2, data_range=1.0))
    ssim_after.append(structural_similarity(original, restored, channel_axis=2, data_range=1.0))

results = pd.DataFrame({
    "image_id": test_df["image_id"],
    "original_id": test_df["original_id"],
    "damage_type": test_df["damage_type"],
    "MAE_before": mae_before,
    "MAE_after": mae_after,
    "PSNR_before": psnr_before,
    "PSNR_after": psnr_after,
    "SSIM_before": ssim_before,
    "SSIM_after": ssim_after
})
results.to_csv(results_dir / "test_metrics_per_image.csv", index=False)


summary_data = results.copy()
summary_data["exact_before"] = np.isinf(summary_data["PSNR_before"]).astype(int)
summary_data["exact_after"] = np.isinf(summary_data["PSNR_after"]).astype(int)
summary_data[["PSNR_before", "PSNR_after"]] = summary_data[
    ["PSNR_before", "PSNR_after"]
].replace(np.inf, np.nan)

summary = summary_data.groupby("damage_type")[
    ["MAE_before", "MAE_after", "PSNR_before", "PSNR_after",
     "SSIM_before", "SSIM_after", "exact_before", "exact_after"]
].mean()
summary = summary.rename(columns={"exact_before": "exact_fraction_before",
                                 "exact_after": "exact_fraction_after"})
summary.to_csv(results_dir / "metrics_by_damage_type.csv")
print("\nRestoration Results by Damage Type:\n", summary.round(4))



rng = np.random.default_rng(RANDOM_STATE)
metric_columns = ["MAE_before", "MAE_after", "PSNR_before", "PSNR_after",
                  "SSIM_before", "SSIM_after"]
original_means = summary_data.groupby("original_id")[metric_columns].mean()

ci_rows = []

for metric in metric_columns:
    values = original_means[metric].dropna().to_numpy()
    if len(values) == 0:
        ci_rows.append({"metric": metric, "mean": np.nan,
                        "ci_low": np.nan, "ci_high": np.nan, "original_count": 0})
        continue
    samples = rng.choice(values, size=(1000, len(values)), replace=True).mean(axis=1)
    ci_rows.append({"metric": metric, "mean": values.mean(),
                    "ci_low": np.quantile(samples, 0.025), "ci_high": np.quantile(samples, 0.975),
                    "original_count": len(values)})
pd.DataFrame(ci_rows).to_csv(results_dir / "bootstrap_ci.csv", index=False)

# Performance comparison with the no-restoration baseline
model.predict(x_test[:1], verbose=0)
start = time.perf_counter()
for i in range(10):
    model.predict(x_test[[i % len(x_test)]], verbose=0)
prediction_time_ms = (time.perf_counter() - start) * 1000 / 10

start = time.perf_counter()
for i in range(10):
    x_test_original[[i % len(x_test_original)]].copy()
baseline_time_ms = (time.perf_counter() - start) * 1000 / 10

comparison = pd.DataFrame([
    {"Model": "No restoration", "MAE": results["MAE_before"].mean(),
     "PSNR_finite_mean": summary_data["PSNR_before"].mean(), "SSIM": results["SSIM_before"].mean(),
     "Exact matches": int(summary_data["exact_before"].sum()), "Training time (s)": 0,
     "Single prediction (ms)": baseline_time_ms, "Size (bytes)": 0},
    {"Model": "U-Net", "MAE": results["MAE_after"].mean(),
     "PSNR_finite_mean": summary_data["PSNR_after"].mean(), "SSIM": results["SSIM_after"].mean(),
     "Exact matches": int(summary_data["exact_after"].sum()), "Training time (s)": best_training_time,
     "Single prediction (ms)": prediction_time_ms, "Size (bytes)": model_path.stat().st_size,
     "Learning rate": best_lr, "Hyperparameter search (s)": search_time}
])
comparison.to_csv(results_dir / "restoration_comparison.csv", index=False)
print("\nRestoration comparison:\n", comparison.round(4).to_string(index=False))

def save_plot(filename):
    plt.tight_layout()
    plt.savefig(results_dir / filename, dpi=160, bbox_inches="tight")
    plt.close()

# 1. Learning curve for the selected U-Net
plt.figure(figsize=(8, 5))
plt.plot(range(1, len(best_history["loss"]) + 1), best_history["loss"], label="Train loss")
plt.plot(range(1, len(best_history["val_loss"]) + 1), best_history["val_loss"], label="Validation loss")
plt.xlabel("Epoch")
plt.ylabel("Combined loss (MAE + SSIM)")
plt.title(f"U-Net learning curve (lr={best_lr})")
plt.legend()
save_plot("01_unet_learning_curve.png")

# 2. Restoration quality before and after, by type of damage.
fig, axes = plt.subplots(1, 3, figsize=(15, 5))
for ax, metric in zip(axes, ["MAE", "PSNR", "SSIM"]):
    summary[[metric + "_before", metric + "_after"]].plot.bar(ax=ax, rot=30)
    ax.set_ylabel(metric + (" (finite dB)" if metric == "PSNR" else ""))
    ax.set_xlabel("Damage type")
    ax.set_title(metric + " before and after")
save_plot("02_quality_by_damage.png")

# 3. Qualitative examples: first test example of each damage class
damage_types = sorted(test_df["damage_type"].unique())
fig, axes = plt.subplots(len(damage_types), 3, figsize=(8, 2.5 * len(damage_types)), squeeze=False)
for row, damage_type in enumerate(damage_types):
    idx = test_df.index[test_df["damage_type"] == damage_type][0]
    for col, image in enumerate([y_test[idx], x_test_original[idx], y_pred[idx]]):
        axes[row, col].imshow(image)
        axes[row, col].set_axis_off()
        axes[row, col].set_title((damage_type + " — " if col == 0 else "") +
                                 ["Original", "Damaged", "Restored"][col])
save_plot("03_restoration_examples.png")
print("\nDone:", results_dir)
