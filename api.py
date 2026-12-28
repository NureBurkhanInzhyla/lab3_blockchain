import hashlib
import io
import json
import re
import os
import logging
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response, JSONResponse
from dotenv import load_dotenv
import requests
from web3 import Web3
from web3.exceptions import Web3Exception, TransactionNotFound
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel
from restoration_policy import model_hashes, CLASSIFIER_PATH, UNET_PATH

load_dotenv()
BLOCK_SIZE = 256
MAX_SIZE = 1024 * 1024
CID_PATTERN = re.compile(r"[A-Za-z0-9]{1,128}")
app = FastAPI(title="Image Integrity API", version="1.0.0",
              description="IPFS, Merkle proofs, oracle reports and blockchain audit.")


class ImageInfo(BaseModel):
    filename: str
    format: str
    width: int
    height: int
    size: int
    sha256: str


class ModelInfo(BaseModel):
    classifierHash: str
    unetHash: str
    modelVersion: str


class Report(BaseModel):
    cid: str
    dataHash: str
    modelVersion: str
    damageType: str
    confidence: float
    features: dict[str, float]
    restoredCID: str
    restoredHash: str
    psnr: float | None
    psnrInfinite: bool
    ssim: float
    tamperTx: str
    logIndex: int
    featureEffects: dict[str, float] | None = None
    explanationMethod: str | None = None
    restorationMethod: str | None = None


@app.get("/api/health")
def health():
    return {"status": "ok", "blockchain": rpc().is_connected(),
            "ipfs": ipfs_available()}


def inspect_bytes(data, filename="image"):
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > MAX_SIZE:
        raise HTTPException(413, "File exceeds 1 MB")

    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ("PNG", "JPEG"):
                raise HTTPException(415, "Only PNG and JPEG are supported")
            if img.size != (32, 32):
                raise HTTPException(422, "Expected 32x32 image")
            image_format = img.format
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            img.load()

    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        raise HTTPException(415, "Invalid image file")

    return ImageInfo(filename=Path(filename or "image").name,
                     format=image_format, width=32, height=32, size=len(data),
                     sha256="0x" + hashlib.sha256(data).hexdigest())


@app.post("/api/images/inspect", response_model=ImageInfo)
async def inspect_image(file: UploadFile = File(...)):
    return inspect_bytes(await file.read(MAX_SIZE + 1), file.filename)


@app.get("/api/models/current", response_model=ModelInfo)
def model_info():
    try:
        rf, unet, version = model_hashes(
            CLASSIFIER_PATH, UNET_PATH
        )
    except FileNotFoundError:
        raise HTTPException(404, "Model files not found")
    return ModelInfo(classifierHash="0x" + rf.hex(), unetHash="0x" + unet.hex(),
                     modelVersion=version)


@app.get("/api/reports/{cid}", response_model=Report)
def read_report(cid: str):
    """Read the report produced by the oracle; this is local, not an on-chain audit."""
    if not CID_PATTERN.fullmatch(cid):
        raise HTTPException(422, "Invalid CID")
    path = Path("runtime/reports") / f"{cid}.json"
    try:
        report = Report.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(404, "Report not found")
    except (ValueError, OSError):
        raise HTTPException(500, "Invalid oracle report")
    if report.cid != cid:
        raise HTTPException(409, "Report CID mismatch")
    return report


def rpc():
    return Web3(Web3.HTTPProvider(os.getenv("RPC_URL", "http://127.0.0.1:8545"),
                                 request_kwargs={"timeout": 25}))


def registry():
    try:
        deployment = json.loads(Path("deployment.json").read_text())
    except (OSError, ValueError):
        raise HTTPException(503, "Deploy the contract first")
    w3 = rpc()
    address = Web3.to_checksum_address(
        deployment.get("registry") or deployment["address"]
    )
    if not w3.eth.get_code(address):
        raise HTTPException(503, "Registry is not deployed on this RPC network")
    return w3, w3.eth.contract(address=address, abi=deployment["abi"])


def ipfs_url():
    return os.getenv("IPFS_API", "http://127.0.0.1:5001").rstrip("/")


def ipfs_available():
    try:
        return requests.post(f"{ipfs_url()}/api/v0/id", timeout=2).ok
    except requests.RequestException:
        return False


def valid_cid(cid):
    if not CID_PATTERN.fullmatch(cid):
        raise HTTPException(422, "Invalid CID")
    return cid


def ipfs_add(data, filename):
    response = requests.post(
        f"{ipfs_url()}/api/v0/add", files={"file": (filename, data)},
        params={"pin": "true"}, timeout=30
    )
    response.raise_for_status()
    return valid_cid(response.json()["Hash"])


def ipfs_cat(cid):
    response = requests.post(
        f"{ipfs_url()}/api/v0/cat", params={"arg": valid_cid(cid)}, timeout=30, stream=True
    )
    with response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > MAX_SIZE:
                raise HTTPException(413, "IPFS file exceeds 1 MB")
    return bytes(data)


def merkle_tree(data):
    leaves = [bytes(Web3.keccak(data[i:i + BLOCK_SIZE]))
              for i in range(0, len(data), BLOCK_SIZE)]
    if not leaves:
        raise HTTPException(400, "Empty file")
    levels = [leaves]
    while len(levels[-1]) > 1:
        previous = levels[-1]
        parents = []
        for i in range(0, len(previous), 2):
            if i + 1 == len(previous):
                parents.append(previous[i])
            else:
                parents.append(bytes(Web3.keccak(b"".join(sorted(previous[i:i+2])))))
        levels.append(parents)
    return levels


def merkle_proof(levels, index):
    proof = []
    for level in levels[:-1]:
        sibling = index ^ 1
        if sibling < len(level):
            proof.append(level[sibling])
        index //= 2
    return proof


def proof_root(leaf, proof):
    for sibling in proof:
        leaf = bytes(Web3.keccak(b"".join(sorted([leaf, sibling]))))
    return leaf


@app.exception_handler(requests.RequestException)
@app.exception_handler(Web3Exception)
def service_error(request, exc):
    logging.getLogger("api").warning("Service operation failed: %s", exc)
    return JSONResponse(status_code=503, content={"detail": "IPFS or blockchain is unavailable; retry"})


@app.get("/api/config")
def config():
    w3, contract = registry()
    chain_id = w3.eth.chain_id
    return {"address": contract.address, "abi": contract.abi, "chainId": chain_id,
            "networkName": "Hardhat Local" if chain_id == 31337 else "Sepolia" if chain_id == 11155111 else str(chain_id),
            "explorer": "https://sepolia.etherscan.io/tx/" if chain_id == 11155111 else None}


@app.get("/api/models/registered")
def model_registration():
    _, contract = registry()
    info = model_info()
    return {key: contract.functions.registeredModels(value).call()
            for key, value in info.model_dump().items()}


@app.post("/api/images/register")
async def prepare_registration(file: UploadFile = File(...)):
    data = await file.read(MAX_SIZE + 1)
    info = inspect_bytes(data, file.filename)
    root = merkle_tree(data)[-1][0]
    cid = ipfs_add(data, info.filename)
    return {**info.model_dump(), "cid": cid, "merkleRoot": Web3.to_hex(root)}


def image_record(contract, cid):
    record = contract.functions.images(valid_cid(cid)).call()
    if not any(record[0]):
        raise HTTPException(404, "Image not registered")
    return {"cid": cid, "merkleRoot": Web3.to_hex(record[0]), "restoredCID": record[1],
            "psnr": record[2] / 100, "ssim": record[3] / 1000, "status": int(record[4]),
            "storageNode": record[5], "modelVersion": record[6], "dataHash": Web3.to_hex(record[7])}


@app.get("/api/images/{cid}")
def get_image(cid: str):
    _, contract = registry()
    return image_record(contract, cid)


def stage_damaged(cid, data):
    directory = Path("runtime/damaged")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{valid_cid(cid)}.png"
    # Immutable until the event is processed. A rejected wallet transaction can be retried
    # using the same file. Do not silently overwrite the oracle input.
    try:
        with path.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        if path.read_bytes() != data:
            raise HTTPException(409, "Another damaged copy is staged for this CID; use the same file")


@app.post("/api/images/{cid}/verify")
async def prepare_verification(cid: str, file: UploadFile = File(...)):
    data = await file.read(MAX_SIZE + 1)
    inspect_bytes(data, file.filename)
    _, contract = registry()
    record = image_record(contract, cid)
    if record["status"] not in (0, 1):
        raise HTTPException(409, "Image has already entered restoration")
    original = ipfs_cat(cid)
    original_tree = merkle_tree(original)
    if Web3.to_hex(original_tree[-1][0]) != record["merkleRoot"]:
        raise HTTPException(409, "Original IPFS data does not match the registered Merkle root")
    candidate = merkle_tree(data)
    if candidate[-1][0] == original_tree[-1][0] and data != original:
        raise HTTPException(409, "Different bytes have the same unordered Merkle root")
    identical = data == original
    if not identical:
        if not contract.functions.registeredModels(model_info().modelVersion).call():
            raise HTTPException(409, "Register the current model version before restoration")
    # Use an authentic proof from the original tree and the corresponding candidate leaf.
    # A missing block is represented by the hash of an empty block.
    original_leaves = original_tree[0]
    candidate_leaves = candidate[0]
    if identical:
        index, leaf = 0, candidate_leaves[0]
    else:
        index = 0
        for i, original_leaf in enumerate(original_leaves):
            candidate_leaf = candidate_leaves[i] if i < len(candidate_leaves) else bytes(Web3.keccak(b""))
            if candidate_leaf != original_leaf:
                index, leaf = i, candidate_leaf
                break
        else:
            # Appended bytes: test the extra block against an existing original position.
            index, leaf = len(original_leaves) - 1, candidate_leaves[len(original_leaves)]
    proof = merkle_proof(original_tree, index)
    valid = proof_root(leaf, proof) == original_tree[-1][0]
    if valid != identical:
        raise HTTPException(409, "Could not demonstrate the file change with this proof")
    if not identical:
        stage_damaged(cid, data)
    return {"cid": cid, "proof": [Web3.to_hex(x) for x in proof],
            "leaf": Web3.to_hex(leaf), "blockIndex": index, "matches": identical,
            "candidateRoot": Web3.to_hex(candidate[-1][0]), "dataHash": Web3.to_hex(Web3.keccak(data))}


@app.get("/api/files/{cid}")
def get_file(cid: str):
    data = ipfs_cat(cid)
    info = inspect_bytes(data)
    return Response(data, media_type="image/png" if info.format == "PNG" else "image/jpeg",
                    headers={"X-Content-Type-Options": "nosniff"})


def audit_records(w3, contract):
    start = int(os.getenv("DEPLOY_BLOCK", "0"))
    latest = w3.eth.block_number
    events = []
    cid_by_hash = {}
    for first in range(start, latest + 1, 10):
        end = min(first + 9, latest)

        for event in contract.events.TamperDetected().get_logs(
            from_block=first, to_block=end
        ):
            cid = event["args"]["cid"]
            cid_by_hash[bytes(Web3.keccak(text=cid))] = cid

        for event_type in (
            contract.events.RestorationCompleted,
            contract.events.RestorationFailed
        ):
            events.extend(
                event_type().get_logs(from_block=first, to_block=end)
            )
    records = []
    timestamps = {}
    for event in sorted(events, key=lambda e: (e["blockNumber"], e["logIndex"]), reverse=True):
        args = event["args"]
        cid = args["cid"]

        if not isinstance(cid, str):
            cid = cid_by_hash.get(bytes(cid), Web3.to_hex(cid))
        block = event["blockNumber"]
        if block not in timestamps:
            timestamps[block] = w3.eth.get_block(block)["timestamp"]
        records.append({"cid": cid, "status": 3 if event["event"] == "RestorationCompleted" else 4,
                        "restoredCID": args.get("restoredCID", ""), "modelVersion": args["modelVersion"],
                        "dataHash": Web3.to_hex(args["dataHash"]), "psnr": args["psnr"] / 100,
                        "ssim": args["ssim"] / 1000, "timestamp": timestamps[block],
                        "transactionHash": Web3.to_hex(event["transactionHash"]), "blockNumber": block})
    return records


@app.get("/api/audit")
def audit():
    w3, contract = registry()
    return {"source": "blockchain", "records": audit_records(w3, contract)}


@app.get("/api/decisions/{cid}")
def decision(cid: str):
    w3, contract = registry()
    record = image_record(contract, cid)
    if record["status"] not in (3, 4):
        raise HTTPException(409, "Restoration result is not confirmed yet")
    event = next((row for row in audit_records(w3, contract) if row["cid"] == cid), None)
    if not event:
        raise HTTPException(503, "Decision event not found; check DEPLOY_BLOCK")
    report = read_report(cid)
    if report.modelVersion != record["modelVersion"] or report.dataHash.lower() != record["dataHash"].lower():
        raise HTTPException(409, "Local report does not match blockchain commitments")
    if record["status"] == 3 and report.restoredCID != record["restoredCID"]:
        raise HTTPException(409, "Restored CID mismatch")
    if report.psnr is None and not report.psnrInfinite:
        raise HTTPException(409, "Missing PSNR in local report")
    if (100 if report.psnrInfinite else round(report.psnr * 100) / 100) != record["psnr"] or (
        round(max(0, min(1, report.ssim)) * 1000) / 1000 != record["ssim"]
    ):
        raise HTTPException(409, "Local metrics do not match blockchain")
    return {**report.model_dump(), "resultTransaction": event["transactionHash"], "status": record["status"]}


@app.get("/api/integrity/{cid}")
def integrity(cid: str):
    _, contract = registry()
    record = image_record(contract, cid)
    original = ipfs_cat(cid)
    checks = {"originalMerkleRoot": Web3.to_hex(merkle_tree(original)[-1][0]) == record["merkleRoot"]}
    if record["status"] in (3, 4):
        damaged = (Path("runtime/damaged") / f"{cid}.png")
        checks["inputHash"] = damaged.exists() and Web3.to_hex(Web3.keccak(damaged.read_bytes())) == record["dataHash"]
        report = read_report(cid)
        checks["reportCommitments"] = report.dataHash == record["dataHash"] and report.modelVersion == record["modelVersion"]
        if record["status"] == 3:
            checks["restoredCID"] = report.restoredCID == record["restoredCID"]
            checks["restoredHashMatchesLocalReport"] = Web3.to_hex(Web3.keccak(ipfs_cat(record["restoredCID"]))) == report.restoredHash
    return {"valid": all(checks.values()), "checks": checks}


@app.get("/api/transactions/{txhash}")
def receipt(txhash: str):
    if not re.fullmatch(r"0x[0-9a-fA-F]{64}", txhash):
        raise HTTPException(422, "Invalid transaction hash")
    try:
        result = rpc().eth.get_transaction_receipt(txhash)
    except TransactionNotFound:
        raise HTTPException(404, "Transaction not found")
    return {"transactionHash": Web3.to_hex(result.transactionHash), "blockNumber": result.blockNumber,
            "status": int(result.status), "gasUsed": result.gasUsed,
            "from": result["from"], "to": result["to"]}
