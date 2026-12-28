import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from api import app, MAX_SIZE


def image_bytes(fmt="PNG", size=(32, 32)):
    out = io.BytesIO()
    Image.new("RGB", size, (50, 100, 150)).save(out, format=fmt)
    return out.getvalue()


class APITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cwd = Path.cwd()
        os.chdir(self.temp.name)
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        os.chdir(self.cwd)
        self.temp.cleanup()

    def upload(self, data, name="image.png"):
        return self.client.post("/api/images/inspect", files={"file": (name, data, "image/png")})

    def test_png(self):
        data = image_bytes()
        r = self.upload(data)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["sha256"], "0x" + hashlib.sha256(data).hexdigest())
        self.assertEqual(r.json()["format"], "PNG")

    def test_jpeg(self):
        r = self.upload(image_bytes("JPEG"), "image.jpg")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["format"], "JPEG")

    def test_wrong_dimensions(self):
        self.assertEqual(self.upload(image_bytes(size=(64, 32))).status_code, 422)

    def test_wrong_format(self):
        self.assertEqual(self.upload(image_bytes("GIF")).status_code, 415)

    def test_invalid_image(self):
        self.assertEqual(self.upload(b"not an image").status_code, 415)

    def test_empty(self):
        self.assertEqual(self.upload(b"").status_code, 400)

    def test_size_limit(self):
        self.assertEqual(self.upload(b"x" * (MAX_SIZE + 1)).status_code, 413)

    def test_missing_field(self):
        self.assertEqual(self.client.post("/api/images/inspect").status_code, 422)

    def test_models_missing(self):
        self.assertEqual(self.client.get("/api/models/current").status_code, 404)

    def test_model_version(self):
        Path("models").mkdir()
        Path("models/random_forest.pkl").write_bytes(b"rf")
        Path("models/unet_restoration.keras").write_bytes(b"u")
        r = self.client.get("/api/models/current")
        self.assertEqual(r.status_code, 200)
        expected = hashlib.sha256(hashlib.sha256(b"rf").digest() + hashlib.sha256(b"u").digest()).hexdigest()
        self.assertEqual(r.json()["modelVersion"], "0x" + expected)

    def test_report_missing(self):
        self.assertEqual(self.client.get("/api/reports/bafkexample").status_code, 404)

    def test_report_bad_cid(self):
        self.assertEqual(self.client.get("/api/reports/bad.cid").status_code, 422)

    def test_report(self):
        Path("runtime/reports").mkdir(parents=True)
        report = {"cid": "bafkexample", "dataHash": "0x01", "modelVersion": "0x02",
                  "damageType": "noise", "confidence": .8, "features": {"noise_std": 5.0},
                  "restoredCID": "bafkresult", "restoredHash": "0x03", "psnr": 29.0,
                  "psnrInfinite": False, "ssim": .9, "tamperTx": "0x04", "logIndex": 0}
        Path("runtime/reports/bafkexample.json").write_text(json.dumps(report))
        r = self.client.get("/api/reports/bafkexample")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {
            **report,
            "featureEffects": None,
            "explanationMethod": None,
            "restorationMethod": None
        })
        report["cid"] = "other"
        Path("runtime/reports/bafkexample.json").write_text(json.dumps(report))
        
        self.assertEqual(self.client.get("/api/reports/bafkexample").status_code, 409)

    def test_invalid_report(self):
        Path("runtime/reports").mkdir(parents=True)
        Path("runtime/reports/bafkexample.json").write_text("not JSON")
        self.assertEqual(self.client.get("/api/reports/bafkexample").status_code, 500)

    def test_audit_not_connected(self):
        self.assertEqual(self.client.get("/api/audit").status_code, 503)

    def test_openapi(self):
        r = self.client.get("/openapi.json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("/api/images/inspect", r.json()["paths"])


if __name__ == "__main__":
    unittest.main()
