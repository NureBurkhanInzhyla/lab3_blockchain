import argparse
import asyncio
import json
import logging
from pathlib import Path
import pickle
import hashlib
import time
from dotenv import load_dotenv
import numpy as np
import cv2
import requests
from web3 import Web3
from web3.exceptions import TransactionNotFound
from skimage.metrics import peak_signal_noise_ratio, structural_similarity
from tensorflow.keras.models import load_model
import os


FEATURES = [
    "laplacian_var", "noise_std", "blockiness_score",
    "edge_density", "dct_zero_ratio"
]
DAMAGE_TYPES = [
    "blur", "compression", "cropping",
    "missing_blocks", "noise"
]
PENDING = 1
TAMPERED = 2
BLOCK_SIZE = 256
log = logging.getLogger(__name__)

class InvalidImage(ValueError):
    pass

class Oracle:
    def __init__(self):
        load_dotenv()
        self.web3 = Web3(Web3.HTTPProvider(os.environ["RPC_URL"], request_kwargs={"timeout": 30}))
        if not self.web3.is_connected():
            raise ConnectionError("Couldn't connect to blockchain")

        deployment = json.loads(Path("deployment.json").read_text())

        self.contract = self.web3.eth.contract(
            address=Web3.to_checksum_address(deployment["address"]),
            abi=deployment["abi"]
        )
        self.account = self.web3.eth.account.from_key(os.environ["ORACLE_PRIVATE_KEY"])
        role = self.contract.functions.ORACLE_ROLE().call()
        if not self.contract.functions.hasRole(role, self.account.address).call():
            raise ValueError("Account has no ORACLE_ROLE")

        self.ipfs_api = os.getenv("IPFS_API", "http://127.0.0.1:5001").rstrip("/")
        self.classifier_path = Path("models/random_forest.pkl")
        self.unet_path = Path("models/unet_restoration.keras")
        self.classifier_hash, self.unet_hash, self.model_version = (
            self.model_hashes(self.classifier_path, self.unet_path)
        )

        if not self.contract.functions.registeredModels(self.model_version).call():
            raise ValueError("Register the model version in the contract first")

        with self.classifier_path.open("rb") as file:
            self.rf_model = pickle.load(file)

        self.unet_model = load_model(self.unet_path, compile=False)

        Path("runtime").mkdir(exist_ok=True)

        self.state_path = Path("runtime/oracle_state.json")
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text())
        else:
            self.state = {
                "next_block": int(os.environ["DEPLOY_BLOCK"]),
                "next_log_index": 0
            }
        if "next_block" not in self.state:
            raise ValueError("Old request-based state: remove it for a fresh deployment")

        self.input_dir = Path("runtime/damaged")
        self.input_dir.mkdir(exist_ok=True)
        self.report_dir = Path("runtime/reports")
        self.report_dir.mkdir(exist_ok=True)
        
    def get_dct_zero_ratio(self, gray_img):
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

    def load_image_by_cid(self, cid):
        if not cid or len(cid) > 128 or not cid.isascii() or not cid.isalnum():
                raise InvalidImage("Invalid CID")
        
        response = requests.post(
            f"{self.ipfs_api}/api/v0/cat", params={"arg": cid}, timeout=30
        )

        response.raise_for_status()
        img = self.decode_image(response.content)
        return img, response.content

    def calculate_features(self, img):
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

        dct_zero_ratio = self.get_dct_zero_ratio(gray_img)

        return [float(laplacian_var), float(noise_std), float(blockiness_score), edge_density, float(dct_zero_ratio)]

    @staticmethod
    def model_hashes(classifier_path, unet_path):
        classifier_hash = hashlib.sha256(
            classifier_path.read_bytes()
        ).digest()

        unet_hash = hashlib.sha256(
            unet_path.read_bytes()
        ).digest()

        model_version = hashlib.sha256(
            classifier_hash + unet_hash
        ).hexdigest()

        return classifier_hash, unet_hash, "0x" + model_version

    def save_to_ipfs(self, data, filename):
        response = requests.post(
            f"{self.ipfs_api}/api/v0/add",
            files={"file": (filename, data)}, params={"pin": "true"}, timeout=30
        )
        response.raise_for_status()
        return response.json()["Hash"]

    def send_transaction(self, function):
        transaction = function.build_transaction({
            "from": self.account.address,
            "nonce": self.web3.eth.get_transaction_count(self.account.address, "pending"),
            "chainId": self.web3.eth.chain_id
        })
        signed = self.account.sign_transaction(transaction)
        raw = bytes(signed.raw_transaction)
        self.state["pending_tx"] = {
            "raw": "0x" + raw.hex(), "hash": Web3.to_hex(Web3.keccak(raw)),
            "block": self.state["next_block"], "log_index": self.state["next_log_index"]
        }
        self.save_state()

    @staticmethod
    def merkle_root(data):
        leaves = [bytes(Web3.keccak(data[i:i + BLOCK_SIZE]))
                    for i in range(0, len(data), BLOCK_SIZE)]
        if not leaves:
            raise InvalidImage("Empty file")
        
        while len(leaves) > 1:
            parents = []
            for i in range(0, len(leaves), 2):
                if i + 1 == len(leaves):
                    parents.append(leaves[i])
                else:
                    parents.append(bytes(Web3.keccak(b"".join(sorted(leaves[i:i + 2])))))
            leaves = parents
        
        return leaves[0]

    @staticmethod
    def decode_image(data):
        if not data:
            raise InvalidImage("Empty file")
        try:
            img = cv2.imdecode(
                np.frombuffer(data, dtype=np.uint8),
                cv2.IMREAD_COLOR
            )
        except cv2.error as error:
            raise InvalidImage("Invalid image file") from error

        if img is None:
            raise InvalidImage("Invalid image file")

        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        if img.shape != (32, 32, 3):
            raise InvalidImage("Expected 32x32 RGB image")

        return img

    @staticmethod
    def encode_image(img):
        success, buffer = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        if not success:
            raise InvalidImage("Could not encode restored image")
        return buffer.tobytes()


    def send_restoration_result_to_contract(self, cid, psnr, ssim, restored_cid, data_hash):
        function = self.contract.functions.recordRestorationResult(cid, psnr, ssim, restored_cid, self.model_version, data_hash)

        self.send_transaction(function)

    def advance(self, block_number, log_index):
        self.state = {
            "next_block": block_number,
            "next_log_index": log_index + 1
        }
        self.save_state()

    def check_confirmed_transaction(self):
        pending = self.state["pending_tx"]
        tx_hash = pending["hash"]
        try:
            receipt = self.web3.eth.get_transaction_receipt(tx_hash)
        except TransactionNotFound:
     
            try:
                self.web3.eth.send_raw_transaction(bytes.fromhex(pending["raw"][2:]))
            except Exception:
                log.warning("Broadcast uncertain; will check %s again", tx_hash, exc_info=True)
            return False

        if receipt.status != 1:
            del self.state["pending_tx"]
            self.save_state()
            raise RuntimeError(f"Transaction reverted: {tx_hash}")

        log.info("Restoration completed: %s", tx_hash)
        self.advance(pending["block"], pending["log_index"])
        return True

    def restore_image(self, img, damage_type):
        img_float = img.astype(np.float32) / 255.0

        damage_channels = np.zeros(
            (32, 32, len(DAMAGE_TYPES)),
            dtype=np.float32
        )

        damage_channels[:, :, DAMAGE_TYPES.index(damage_type)] = 1.0

        inp = np.concatenate(
            [img_float, damage_channels],
            axis=-1
        )

        inp = np.expand_dims(inp, axis=0)

        pred = self.unet_model.predict(inp, verbose=0)[0]

        return np.clip(pred, 0.0, 1.0)


    def classify_image(self, features):
        damage_type = str(self.rf_model.predict([features])[0])
        probabilities = self.rf_model.predict_proba([features])[0]
        confidence = float(np.max(probabilities))
        return damage_type, confidence

    def save_state(self):
        temp_path = self.state_path.with_suffix(".tmp")
        with temp_path.open("w") as file:
            json.dump(self.state, file)
            file.flush()
            os.fsync(file.fileno())
        temp_path.replace(self.state_path)

    def handle_event(self, event):
        cid = event["args"]["cid"]
        record = self.contract.functions.images(cid).call()

        if record[4] != TAMPERED:
            log.info("Skip already finalized image %s", cid)
            self.advance(event["blockNumber"], event["logIndex"])
            return

        original_img, original_data = self.load_image_by_cid(cid)
        data = (self.input_dir / f"{cid}.png").read_bytes()
        img = self.decode_image(data)
        data_hash = Web3.keccak(data)

        if self.merkle_root(original_data) != record[0]:
            raise InvalidImage("Original does not match registered Merkle root")
        if self.merkle_root(data) == record[0]:
            raise InvalidImage("Staged image does not demonstrate a Merkle mismatch")

        features = self.calculate_features(img)
        damage_type, confidence = self.classify_image(features)

        if damage_type == "clean":
            restored_img = img.copy()
        else:
            restored = self.restore_image(img, damage_type)
            restored_img = np.rint(restored * 255).astype(np.uint8)

        original_float = original_img.astype(np.float32) / 255.0
        restored_float = restored_img.astype(np.float32) / 255.0
        exact = np.array_equal(original_img, restored_img)
        psnr_value = None if exact else float(peak_signal_noise_ratio(
            original_float, restored_float, data_range=1.0
        ))
        ssim_value = float(structural_similarity(
            original_float, restored_float, channel_axis=2, data_range=1.0
        ))

        psnr = 10000 if exact else int(round(psnr_value * 100))
        ssim = int(round(np.clip(ssim_value, 0.0, 1.0) * 1000))

        restored_data = self.encode_image(restored_img)
        restored_cid = self.save_to_ipfs(restored_data, "restored.png")

        report = {
            "cid": cid,
            "dataHash": Web3.to_hex(data_hash),
            "modelVersion": self.model_version,
            "damageType": damage_type,
            "confidence": confidence,
            "features": dict(zip(FEATURES, features)),
            "restoredCID": restored_cid,
            "restoredHash": Web3.to_hex(Web3.keccak(restored_data)),
            "psnr": psnr_value,
            "psnrInfinite": exact,
            "ssim": ssim_value,
            "tamperTx": Web3.to_hex(event["transactionHash"]),
            "logIndex": event["logIndex"]
        }
        (self.report_dir / f"{cid}.json").write_text(
            json.dumps(report, allow_nan=False, indent=2), encoding="utf-8"
        )
        log.info("Image %s: %s, confidence=%.3f, PSNR=%s, SSIM=%.4f",
                    cid, damage_type, confidence, "inf" if exact else psnr_value, ssim_value)

        self.send_restoration_result_to_contract(cid, psnr, ssim, restored_cid, data_hash)

    def process_next_event(self):
        if "pending_tx" in self.state:
            return self.check_confirmed_transaction()

        start = self.state["next_block"]
        end = min(start + 9, self.web3.eth.block_number)
        if end < start:
            return False

        events = self.contract.events.TamperDetected().get_logs(from_block=start, to_block=end)
        for event in sorted(events, key=lambda e: (e["blockNumber"], e["logIndex"])):
            if event["blockNumber"] == start and event["logIndex"] < self.state["next_log_index"]:
                continue

            self.state = {
                "next_block": event["blockNumber"],
                "next_log_index": event["logIndex"]
            }
            self.save_state()
            self.handle_event(event)
            return True

        self.state = {"next_block": end + 1, "next_log_index": 0}
        self.save_state()
        return False

    def log_loop(self, poll_interval=2):
        delay = poll_interval

        while True:
            try:
                if not self.process_next_event():
                    time.sleep(poll_interval)
                delay = poll_interval
            except Exception:
                log.exception("Oracle operation failed; retry in %s seconds", delay)
                time.sleep(delay)
                delay = min(delay * 2, 60)
   
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-info", action="store_true")
    args = parser.parse_args()
    if args.model_info:
        hashes = Oracle.model_hashes(
            Path("models/random_forest.pkl"), Path("models/unet_restoration.keras")
        )
        print("Classifier hash:", Web3.to_hex(hashes[0]))
        print("U-Net hash:", Web3.to_hex(hashes[1]))
        print("Model version:", hashes[2])
        return

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler("oracle.log", encoding="utf-8"), logging.StreamHandler()]
    )

    while True:
        try:
            oracle = Oracle()
            break
        except (ConnectionError, requests.exceptions.RequestException):
            log.exception("RPC unavailable; retry in 5 seconds")
            time.sleep(5)

    oracle.log_loop()


if __name__ == "__main__":
    main()