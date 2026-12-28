import hashlib
from pathlib import Path

DAMAGE_TYPES = ["blur", "compression", "cropping", "missing_blocks", "noise"]
CLASSIFIER_PATH = Path("models/random_forest.pkl")
UNET_PATH = Path("models/unet_restoration.keras")


def unet_input(img, damage_type):
    import numpy as np

    if img.shape != (32, 32, 3):
        raise ValueError("Expected 32x32 RGB image")
    rgb = img.astype(np.float32) / 255.0
    damage_channels = np.zeros((32, 32, len(DAMAGE_TYPES)), dtype=np.float32)
    damage_channels[:, :, DAMAGE_TYPES.index(damage_type)] = 1.0
    return np.concatenate([rgb, damage_channels], axis=-1)


def restore_by_type(img, damage_type, restore_unet):
    import numpy as np

    if damage_type == "clean":
        return img.copy(), "No restoration"
    restored = restore_unet(img, damage_type)
    return np.rint(np.clip(restored, 0.0, 1.0) * 255).astype(np.uint8), "U-Net"


def model_hashes(classifier_path=CLASSIFIER_PATH, unet_path=UNET_PATH):
    classifier_hash = hashlib.sha256(classifier_path.read_bytes()).digest()
    unet_hash = hashlib.sha256(unet_path.read_bytes()).digest()
    version = hashlib.sha256(classifier_hash + unet_hash).hexdigest()
    return classifier_hash, unet_hash, "0x" + version
