import { expect } from "chai";
import { network } from "hardhat";
import { MerkleTree } from "merkletreejs";
import keccak256 from "keccak256";

const { ethers } = await network.create();

describe("VerificationRegistry Tests", function(){
    let admin: any;
    let oracle: any;
    let slasher: any;
    let node: any;
    let user: any;

    let token: any;
    let staking: any;
    let registry: any;

    const INITIAL_SUPPLY = ethers.parseEther("1000000");
    const SAMPLE_CID = "bafkreihptxjg6w2lfc5fi3pkaz3g7l6d5v5gy7dzefn5d7vfmhcpkoehha";

    let merkleTree: MerkleTree;
    let merkleRoot: string;
    let leaves: Buffer[];

    const originalBlocks = [
        Buffer.from("Block_0_Header"),
        Buffer.from("Block_1_Payload"),
        Buffer.from("Block_2_Payload"),
        Buffer.from("Block_3_Footer"),
    ];
  
    beforeEach(async function () {
        [admin, oracle, slasher, node, user] = await ethers.getSigners();

        leaves = originalBlocks.map((block) => keccak256(block));
        merkleTree = new MerkleTree(leaves, keccak256, { sortPairs: true });
        merkleRoot = "0x" + merkleTree.getRoot().toString("hex");

        const RegistryFactory = await ethers.getContractFactory("VerificationRegistry");
        registry = await RegistryFactory.deploy(admin.address, oracle.address);
        await registry.waitForDeployment();
    });

    it("1. Should register image and emit ImageRegistered event", async function () {
        await expect(registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address))
        .to.emit(registry, "ImageRegistered")
        .withArgs(SAMPLE_CID, merkleRoot, node.address);

        const record = await registry.images(SAMPLE_CID);
        expect(record.status).to.equal(0); // 0 = Registered
    });

    it("2. Should not allow to add same image", async function (){
        await expect(registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address));

        await expect(registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address))
        .to.be.revertedWithCustomError(registry, "ImageExists");
    });

    it("3. Should verify valid Merkle proof and set status to Verified (1)", async function () {
        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);

        const validLeaf = "0x" + keccak256(originalBlocks[1]).toString("hex");
        const validProof = merkleTree.getHexProof(validLeaf);

        await expect(registry.connect(user).verifyMerkleProof(SAMPLE_CID, validProof, validLeaf))
        .to.emit(registry, "ImageVerified")
        .withArgs(SAMPLE_CID);

        const record = await registry.images(SAMPLE_CID);
        expect(record.status).to.equal(1); // 1 = Verified
    });

    it("4. Should revert ImageNotFound if image CID is not registered", async function () {
        const nonexistentCID = "bafkreihnonexistentcid123456789";
        const leaf = "0x" + keccak256(originalBlocks[0]).toString("hex");

        await expect(
        registry.connect(user).verifyMerkleProof(nonexistentCID, [], leaf)
        ).to.be.revertedWithCustomError(registry, "ImageNotFound");
    });

    it("5. Should revert when non-oracle calls recordRestorationResult", async function () {
        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);

        const tamperedLeaf = "0x" + keccak256(Buffer.from("CORRUPTED")).toString("hex");
        await registry.connect(user).verifyMerkleProof(SAMPLE_CID, [], tamperedLeaf);

        const mockDataHash = ethers.keccak256(ethers.toUtf8Bytes("input_payload"));

        await expect(
        registry
            .connect(user)
            .recordRestorationResult(SAMPLE_CID, 31, 94, "QmRestoredCID", "PConv-v1.2", mockDataHash)
        ).to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
    });

    it("6. Should revert recordRestorationResult if current status is not Tampered", async function () {
        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);
        const mockDataHash = ethers.keccak256(ethers.toUtf8Bytes("input_payload"));

        await expect(
        registry
            .connect(oracle)
            .recordRestorationResult(SAMPLE_CID, 31, 94, "QmRestoredCID", "PConv-v1.2", mockDataHash)
        ).to.be.revertedWithCustomError(registry, "InvalidImageStatus");
    });

    it("7. Should emit OracleAddressUpdated event when admin updates oracle address", async function () {
        const newOracleAddress = node.address;

        await expect(registry.connect(admin).updateOracleAddress(oracle.address, newOracleAddress))
            .to.emit(registry, "OracleAddressUpdated")
            .withArgs(oracle.address, newOracleAddress);
    });

    it("8. Should revert EnforcedPause when contract is paused by admin", async function () {
        await registry.connect(admin).pause();

        await expect(registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address))
        .to.be.revertedWithCustomError(registry, "EnforcedPause");
    });

    it("9. Should emit RestorationCompleted event when PSNR >= 28", async function () {
        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);
        const invalidLeaf = "0x" + keccak256(Buffer.from("CORRUPTED_DATA")).toString("hex");
        await registry.connect(user).verifyMerkleProof(SAMPLE_CID, [], invalidLeaf);

        const mockRestoredCID = "QmRestoredImageData999999999999999999999999999";
        const mockPSNR = 3100; 
        const mockSSIM = 940;
        const mockModelVersion = "PConv-UNet-v1.2.0";
        const mockDataHash = ethers.keccak256(ethers.toUtf8Bytes("binary_payload"));

        await expect(
        registry.connect(oracle).recordRestorationResult(
            SAMPLE_CID,
            mockPSNR,
            mockSSIM,
            mockRestoredCID,
            mockModelVersion,
            mockDataHash
        )
        )
        .to.emit(registry, "RestorationCompleted")
        .withArgs(
            SAMPLE_CID,
            mockRestoredCID,
            mockPSNR,
            mockSSIM,
            mockModelVersion,
            mockDataHash
        );
    });

    it("10. Should emit RestorationFailed event when PSNR < 28", async function () {
        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);
        const invalidLeaf = "0x" + keccak256(Buffer.from("CORRUPTED_DATA")).toString("hex");
        await registry.connect(user).verifyMerkleProof(SAMPLE_CID, [], invalidLeaf);

        const mockRestoredCID = "QmFailedRestorationCID";
        const mockPSNR = 2000; 
        const mockSSIM = 500;
        const mockModelVersion = "PConv-UNet-v1.2.0";
        const mockDataHash = ethers.keccak256(ethers.toUtf8Bytes("binary_payload"));

        await expect(
        registry.connect(oracle).recordRestorationResult(
            SAMPLE_CID,
            mockPSNR,
            mockSSIM,
            mockRestoredCID,
            mockModelVersion,
            mockDataHash
        )
        )
        .to.emit(registry, "RestorationFailed")
        .withArgs(SAMPLE_CID, mockPSNR);

        const record = await registry.images(SAMPLE_CID);
        expect(record.status).to.equal(4); // 4 = Failed
    });

    it("11. Calling recordRestorationResult twice on the same image throws InvalidImageStatus", async function () {
        let leafTampered = ethers.keccak256(ethers.toUtf8Bytes("corrupted_image_chunk"));

        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);
        await registry.connect(user).verifyMerkleProof(SAMPLE_CID, [], leafTampered);

        const dataHash = ethers.keccak256(ethers.toUtf8Bytes("restored_data"));
        await registry.connect(oracle).recordRestorationResult(SAMPLE_CID, 31, 92, "QmRestoredImageData999999999999999999999999999", "v1", dataHash);

        await expect(
            registry.connect(oracle).recordRestorationResult(SAMPLE_CID, 35, 99, "QmRestoredImageData999999999999999999999999999", "v2", dataHash)
        ).to.be.revertedWithCustomError(registry, "InvalidImageStatus");
    });

    it("12. Multiple verifyMerkleProof calls dynamically update image status", async function () {
        const leafValid = "0x" + keccak256(originalBlocks[1]).toString("hex");
        const validProof = merkleTree.getHexProof(leaves[1]);
        const leafTampered = ethers.keccak256(ethers.toUtf8Bytes("corrupted_image_chunk"));

        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);

        await registry.connect(user).verifyMerkleProof(SAMPLE_CID, validProof, leafValid);
        expect((await registry.images(SAMPLE_CID)).status).to.equal(1);

        await registry.connect(user).verifyMerkleProof(SAMPLE_CID, [], leafTampered);
        expect((await registry.images(SAMPLE_CID)).status).to.equal(2);
    
        await registry.connect(user).verifyMerkleProof(SAMPLE_CID, validProof, leafValid);
        expect((await registry.images(SAMPLE_CID)).status).to.equal(1);
    });

})