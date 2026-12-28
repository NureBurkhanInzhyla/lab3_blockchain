import { expect } from "chai";
import { network } from "hardhat";

const { ethers } = await network.create();

describe("System Integration Tests", function (){
    let admin: any;
    let oracle: any;
    let node: any;
    let user: any;

    let token: any;
    let staking: any;
    let registry: any;

    const INITIAL_SUPPLY = ethers.parseEther("1000000");
    const STAKE_AMOUNT = ethers.parseEther("1000");
    const SAMPLE_CID = "QmXoypizjW3WknFiJnKLwHCnL72vedxjQkDDP1mXWo6uco";
    const RESTORED_CID = "QmRestoredImageHash9999999999999999999999999";

    let leafValid: string;
    let leafTampered: string;
    let merkleRoot: string;
    let emptyProof: string[];

    beforeEach(async function () {
        [admin, oracle, node, user] = await ethers.getSigners();

        const TokenFactory = await ethers.getContractFactory("SystemToken");
        token = await TokenFactory.deploy(admin.address, INITIAL_SUPPLY);
        await token.waitForDeployment();
  
        const StakingFactory = await ethers.getContractFactory("Staking");
        staking = await StakingFactory.deploy(admin.address, await token.getAddress());
        await staking.waitForDeployment();
  
        const RegistryFactory = await ethers.getContractFactory("VerificationRegistry");
        registry = await RegistryFactory.deploy(admin.address, oracle.address);
        await registry.waitForDeployment();

        const REGISTRY_ROLE = await staking.REGISTRY_ROLE();
        await staking.connect(admin).grantRole(REGISTRY_ROLE, oracle.address);

        await token.connect(admin).transfer(await staking.getAddress(), ethers.parseEther("5000"));
        await token.connect(admin).transfer(node.address, ethers.parseEther("3000"));
        await token.connect(node).approve(await staking.getAddress(), ethers.parseEther("3000"));

    
        leafValid = ethers.keccak256(ethers.toUtf8Bytes("valid_image_chunk"));
        leafTampered = ethers.keccak256(ethers.toUtf8Bytes("corrupted_image_chunk"));
        merkleRoot = leafValid;
        emptyProof = [];
    });

    it("1. Full scenario: Stake -> Register -> Verify Valid -> Reward Node", async function () {
        await staking.connect(node).depositStake(STAKE_AMOUNT);
        expect(await staking.stakes(node.address)).to.equal(STAKE_AMOUNT);

        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);

        await expect(registry.connect(user).verifyMerkleProof(SAMPLE_CID, emptyProof, leafValid))
            .to.emit(registry, "ImageVerified")
            .withArgs(SAMPLE_CID);

        const record = await registry.images(SAMPLE_CID);
        const reward = ethers.parseEther("100");
        await expect(staking.connect(oracle).rewardNode(record.storageNode, reward))
            .to.emit(staking, "NodeRewarded")
            .withArgs(node.address, reward);

        expect(await token.balanceOf(node.address)).to.equal(ethers.parseEther("2100"));
    });

    it("2. Tamper & Restoration scenario: Register -> Detect Tamper -> Slash Node -> Oracle Restore", async function () {
        await staking.connect(node).depositStake(STAKE_AMOUNT);
        await registry.connect(user).registerImage(SAMPLE_CID, merkleRoot, node.address);

        await expect(registry.connect(user).verifyMerkleProof(SAMPLE_CID, emptyProof, leafTampered))
            .to.emit(registry, "TamperDetected")
            .withArgs(SAMPLE_CID);

        const record = await registry.images(SAMPLE_CID);
        const penalty = ethers.parseEther("400");
        await expect(staking.connect(oracle).slashNode(record.storageNode, penalty))
            .to.emit(staking, "NodeSlashed")
            .withArgs(node.address, penalty);

        const dataHash = ethers.keccak256(ethers.toUtf8Bytes("restoration_payload"));
        await expect(registry.connect(oracle).recordRestorationResult(SAMPLE_CID, 3200, 950, RESTORED_CID, "PConv-v1", dataHash))
            .to.emit(registry, "RestorationCompleted")
            .withArgs(SAMPLE_CID, RESTORED_CID, 3200, 950, "PConv-v1", dataHash);
    });

   
})