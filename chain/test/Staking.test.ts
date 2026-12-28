import { expect } from "chai";
import { network } from "hardhat";

const { ethers } = await network.create();

describe("Staking Unit Tests", function () {
    let admin: any;
    let node: any;
    let user: any;
    let token: any;
    let staking: any;

    const INITIAL_SUPPLY = ethers.parseEther("1000000");
    const STAKE_AMOUNT = ethers.parseEther("1000");

    beforeEach(async function () {
        [admin, node, user] = await ethers.getSigners();

        const TokenFactory = await ethers.getContractFactory("SystemToken");
        token = await TokenFactory.deploy(admin.address, INITIAL_SUPPLY);
        await token.waitForDeployment();

        const StakingFactory = await ethers.getContractFactory("Staking");
        staking = await StakingFactory.deploy(admin.address, await token.getAddress());
        await staking.waitForDeployment();

        const REGISTRY_ROLE = await staking.REGISTRY_ROLE();
        await staking.connect(admin).grantRole(REGISTRY_ROLE, admin.address);

        await token.connect(admin).transfer(node.address, STAKE_AMOUNT);
        await token.connect(node).approve(await staking.getAddress(), STAKE_AMOUNT);
    });

    it("1. Should allowe node to deposit stake and emit StakeDeposited", async function (){
        await expect(staking.connect(node).depositStake(STAKE_AMOUNT))
            .to.emit(staking, "StakeDeposited")
            .withArgs(node.address, STAKE_AMOUNT);
        expect(await staking.stakes(node.address)).to.equal(STAKE_AMOUNT);
    })

    it("2. Should throw InsufficientStake when given deposit stake is zero", async function (){
        await expect(staking.connect(node).depositStake(0)).to.revertedWithCustomError(staking, "InsufficientStake");
    })
    
    it("3. Should allow to withdraw stake and emit StakeWithdrawn", async function(){
        await staking.connect(node).depositStake(STAKE_AMOUNT);
        await expect(staking.connect(node).withdrawStake(50)).to.emit(staking, "StakeWithdrawn").withArgs(node.address, 50);
    })

    it("4. Should throw InsufficientStake when withdrawal exceeds current stake balance", async function(){
        await staking.connect(node).depositStake(STAKE_AMOUNT);
        await expect(
            staking.connect(node).withdrawStake(ethers.parseEther("1500"))
        ).to.be.revertedWithCustomError(staking, "InsufficientStake");
    })

    it("5 Should allow admin/slasher to slash stake and emit NodeSlashed", async function () {
        await staking.connect(node).depositStake(STAKE_AMOUNT);
        const slashAmount = ethers.parseEther("300");
        await expect(staking.connect(admin).slashNode(node.address, slashAmount))
            .to.emit(staking, "NodeSlashed")
            .withArgs(node.address, slashAmount);
        expect(await staking.stakes(node.address)).to.equal(ethers.parseEther("700"));
    });

    it("6. Should revert slashNode when called by non-admin", async function () {
        await staking.connect(node).depositStake(STAKE_AMOUNT);
        await expect(staking.connect(user).slashNode(node.address, ethers.parseEther("100")))
        .to.be.revertedWithCustomError(staking, "UnauthorizedAccess");
    });

   it("7. Should cap slash penalty to available stake when slash amount exceeds stake", async function () {
        await staking.connect(node).depositStake(STAKE_AMOUNT);
        await expect(staking.connect(admin).slashNode(node.address, ethers.parseEther("2000")))
            .to.emit(staking, "NodeSlashed")
            .withArgs(node.address, STAKE_AMOUNT);
        expect(await staking.stakes(node.address)).to.equal(0);
    });

    it("8. Should allow admin to reward node and emit NodeRewarded", async function () {
        const rewardAmount = ethers.parseEther("200");
        await token.connect(admin).transfer(await staking.getAddress(), rewardAmount);

        await expect(staking.connect(admin).rewardNode(node.address, rewardAmount))
            .to.emit(staking, "NodeRewarded")
            .withArgs(node.address, rewardAmount);
    });

    it("9. Should throw InsufficientStake when slashing node with zero stake", async function () {
        await expect(staking.connect(admin).slashNode(user.address, ethers.parseEther("100")))
            .to.be.revertedWithCustomError(staking, "InsufficientStake");
    });

    it("10. Sequential withdrawals deplete stake and revert on zero balance", async function () {
        await staking.connect(node).depositStake(STAKE_AMOUNT);

        await staking.connect(node).withdrawStake(ethers.parseEther("400"));
        expect(await staking.stakes(node.address)).to.equal(ethers.parseEther("600"));

        await staking.connect(node).withdrawStake(ethers.parseEther("600"));
        expect(await staking.stakes(node.address)).to.equal(0);

        await expect(
            staking.connect(node).withdrawStake(1)
        ).to.be.revertedWithCustomError(staking, "InsufficientStake");
    });

    it("11. Sequential slashNode throws InsufficientStake", async function () {
        await staking.connect(node).depositStake(STAKE_AMOUNT);

        await staking.connect(admin).slashNode(node.address, ethers.parseEther("700"));
        expect(await staking.stakes(node.address)).to.equal(ethers.parseEther("300"));

        await expect(staking.connect(admin).slashNode(node.address, ethers.parseEther("500")))
            .to.emit(staking, "NodeSlashed")
            .withArgs(node.address, ethers.parseEther("300"));

        await expect(
            staking.connect(admin).slashNode(node.address, ethers.parseEther("100"))
        ).to.be.revertedWithCustomError(staking, "InsufficientStake");
    });

    it("12. Should revert constructor when admin or token address is zero", async function () {
        const StakingFactory = await ethers.getContractFactory("Staking");
        await expect(
            StakingFactory.deploy(ethers.ZeroAddress, await token.getAddress())
        ).to.be.revertedWithCustomError(staking, "ZeroAddress");

        await expect(
            StakingFactory.deploy(admin.address, ethers.ZeroAddress)
        ).to.be.revertedWithCustomError(staking, "ZeroAddress");
    });

    it("13. Should revert withdrawStake when amount is zero", async function () {
        await expect(
            staking.connect(node).withdrawStake(0)
        ).to.be.revertedWithCustomError(staking, "InsufficientStake");
    });

    it("14. Should allow admin to set registry address and revert on ZeroAddress", async function () {
        await expect(
            staking.connect(admin).setRegistryAddress(ethers.ZeroAddress)
        ).to.be.revertedWithCustomError(staking, "ZeroAddress");

        await staking.connect(admin).setRegistryAddress(user.address);
        expect(await staking.registryAddress()).to.equal(user.address);
    });

    it("15. Should revert with TransferFailed when underlying ERC20 returns false", async function () {
        const MockTokenFactory = await ethers.getContractFactory("MockFalseERC20");
        const falseToken = await MockTokenFactory.deploy();
        await falseToken.waitForDeployment();

        const StakingFactory = await ethers.getContractFactory("Staking");
        const badStaking = await StakingFactory.deploy(admin.address, await falseToken.getAddress());
        await badStaking.waitForDeployment();

        const REGISTRY_ROLE = await badStaking.REGISTRY_ROLE();
        await badStaking.connect(admin).grantRole(REGISTRY_ROLE, admin.address);

        await expect(
            badStaking.connect(node).depositStake(ethers.parseEther("100"))
        ).to.be.revertedWithCustomError(badStaking, "TransferFailed");

        await expect(
            badStaking.connect(admin).rewardNode(node.address, ethers.parseEther("100"))
        ).to.be.revertedWithCustomError(badStaking, "TransferFailed");
    });

})