import hashlib
from io import BytesIO
from PIL import Image
import cv2
import numpy as np
import random
import pandas as pd
from pathlib import Path

from sklearn.model_selection import train_test_split
from torchvision.datasets import CIFAR10
from skimage.metrics import structural_similarity as ssim 


RANDOM_STATE = 42
random.seed(RANDOM_STATE)
np.random.seed(RANDOM_STATE)
rng = np.random.default_rng(RANDOM_STATE)

train_full = CIFAR10(root="./data", train=True, download=True)
test_full = CIFAR10(root="./data", train=False, download=True)

train_data = [train_full[i] for i in range(1700)]
test_data = [test_full[i] for i in range(300)]

all_data = [train_full[i] for i in range(1700)] + [test_full[i] for i in range(300)]

unique_data = {}
for image, label in all_data:
    digest = hashlib.sha256(image.tobytes()).hexdigest()
    if digest not in unique_data:
        unique_data[digest] = (image, label)

print("Exact duplicate originals removed:", len(all_data) - len(unique_data))
all_data = list(unique_data.values())

train_data, temp_data = train_test_split(
    all_data,
    test_size=0.30,
    random_state=RANDOM_STATE,
    stratify=[item[1] for item in all_data]
)

val_data, test_data = train_test_split(
    temp_data,
    test_size=0.50,
    random_state=RANDOM_STATE,
    stratify=[item[1] for item in temp_data]
)

BASE_DIR = Path("dataset")


for folder in ["originals/train", "originals/val", "originals/test", "damaged/train", "damaged/val", "damaged/test", "masks/train", "masks/val", "masks/test"]:
    (BASE_DIR / folder).mkdir(parents=True, exist_ok=True)

def add_blur(img):
    return cv2.GaussianBlur(img, (5, 5), 0)

def add_noise(img):
    noise = np.random.normal(0, 25, img.shape)
    noisy_image = img.astype(float) + noise
    noisy_image = np.clip(noisy_image, 0, 255)

    return noisy_image.astype(np.uint8)

def compress_image(img):
    pil_img = Image.fromarray(img)
    buffer = BytesIO()
    pil_img.save(buffer, format="JPEG", quality=25)
    buffer.seek(0)
    return np.array(Image.open(buffer).convert("RGB"))

def crop_image(img):
    cropped = img[4:28, 4:28]
    return cv2.resize(cropped, (32, 32))

def add_missing_blocks(img):
    damaged = img.copy()
    mask = np.ones((32, 32), dtype=np.uint8) * 255

    total_blocks = 16

    blocks_to_remove = int(rng.integers(1, 5))

    selected_blocks = rng.choice(
        total_blocks,
        size=blocks_to_remove,
        replace=False
    )

    for block_index in selected_blocks:
        row = block_index // 4
        col = block_index % 4

        y1 = row * 8
        y2 = y1 + 8

        x1 = col * 8
        x2 = x1 + 8

        damaged[y1:y2, x1:x2] = 0
        mask[y1:y2, x1:x2] = 0

    return damaged, mask

def get_dct_zero_ratio(gray_img):
  h, w = gray_img.shape
  zero_count = 0
  total_count = 0

  for i in range(0, h - 7, 8):
    for j in range(0, w - 7, 8):
      block = np.float32(gray_img[i : i + 8, j : j + 8]) - 128.0
      dct_block = cv2.dct(block)
      zero_count += np.sum(np.abs(dct_block) < 1.0)
      total_count += 64

  return zero_count / (total_count + 1e-8)

def calculate_features(img):
    gray_img = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)

    blurred_for_laplace = cv2.GaussianBlur(gray_img, (5, 5), 0)
    laplacian_var = float(cv2.Laplacian(blurred_for_laplace, cv2.CV_64F).var())

    blurred_for_noise = cv2.GaussianBlur(gray_img, (3, 3), 0)
    noise = (gray_img.astype(float) - blurred_for_noise.astype(float))
    noise_std = np.std(noise)

    gray_float = gray_img.astype(float)
    horizontal = np.abs(np.diff(gray_float, axis=1))

    grid_diffs = horizontal[:, 7::8]

    inner_diffs = np.delete(
        horizontal,
        np.arange(7, horizontal.shape[1], 8),
        axis=1
    )

    blockiness_score = (
        np.mean(grid_diffs) /
        (np.mean(inner_diffs) + 1e-6)
    )

    edges = cv2.Canny(gray_img, 100, 200)
    edge_density = float(
        np.mean(edges > 0)
    )

    dct_zero_ratio = get_dct_zero_ratio(gray_img)

    return {
        "laplacian_var": float(laplacian_var),
        "noise_std": float(noise_std),
        "blockiness_score": float(blockiness_score),
        "edge_density": edge_density,
        "dct_zero_ratio": float(dct_zero_ratio)
    }


damage_types = [
    "noise",
    "blur",
    "compression",
    "cropping",
    "missing_blocks"
]

transformations = {
    "noise": add_noise,
    "blur": add_blur,
    "compression": compress_image,
    "cropping": crop_image
}

def save_rgb(img_array, path):
    Image.fromarray(img_array).save(path)

def save_mask(mask_array, path):
    Image.fromarray(mask_array, mode="L").save(path)

def process_dataset(dataset, split):
    rows = []
   
    
    for index, (image, original_class) in enumerate(dataset):
        original = np.array(image)
        original_id = f"{split}_{index}"
        orig_path = BASE_DIR / f"originals/{split}/{original_id}.png"
        save_rgb(original, orig_path)
    
        empty_mask = np.ones((32, 32), dtype=np.uint8) * 255
    
        clean_id = f"{original_id}_clean"
        clean_img_path = BASE_DIR / f"damaged/{split}/{clean_id}.png"
        clean_mask_path = BASE_DIR / f"masks/{split}/{clean_id}_mask.png"
    
        save_rgb(original, clean_img_path)
        save_mask(empty_mask, clean_mask_path)
    
        clean_features = calculate_features(original)
        rows.append({
            "image_id": clean_id,
            "original_id": original_id,
            "split": split,
            "original_path": orig_path.as_posix(),
            "image_path": clean_img_path.as_posix(),
            "mask_path": clean_mask_path.as_posix(),
            **clean_features,
            "damage_type": "clean"
        })
        
        damage_count = int(rng.integers(1, 4))

        selected_damages = list(
            rng.choice(
                damage_types,
                size=damage_count,
                replace=False
            )
        )

        for damage in selected_damages:
            if damage == "missing_blocks":
                processed_image, mask = add_missing_blocks(original)

            else:
                processed_image = transformations[damage](original)
                mask = empty_mask

            damage_id = f"{original_id}_{damage}"
            damage_img_path = BASE_DIR / f"damaged/{split}/{damage_id}.png"
            damage_mask_path = BASE_DIR / f"masks/{split}/{damage_id}_mask.png"

            save_rgb(processed_image, damage_img_path)
            save_mask(mask, damage_mask_path)

            features = calculate_features(
                processed_image
            )

            rows.append({
                "image_id": damage_id,
                "original_id": original_id,
                "split": split,
                "original_path": orig_path.as_posix(),
                "image_path": damage_img_path.as_posix(),
                "mask_path": damage_mask_path.as_posix(),
                **features,
                "damage_type": damage
            })
     
    return rows


rows = []
rows.extend(process_dataset(train_data, "train"))
rows.extend(process_dataset(val_data, "val"))
rows.extend(process_dataset(test_data, "test"))

df = pd.DataFrame(rows)
assert df.groupby("original_id")["split"].nunique().max() == 1
assert df["image_id"].is_unique

df.to_csv(BASE_DIR / "dataset.csv", index=False)

print("Датасет успішно створено!")
print("Розмір:", df.shape)
print("\nКількість зображень кожного класу:")
print(df["damage_type"].value_counts())



