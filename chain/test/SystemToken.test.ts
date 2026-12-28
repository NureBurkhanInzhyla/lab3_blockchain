import { expect } from "chai";
import { network } from "hardhat";

const { ethers } = await network.create();

describe("SystemToken Unit Tests", function () {
  let admin: any;
  let minter: any;
  let user: any;
  let token: any;

  const INITIAL_SUPPLY = ethers.parseEther("1000000");

  beforeEach(async function () {
    [admin, minter, user] = await ethers.getSigners();

    const TokenFactory = await ethers.getContractFactory("SystemToken");
    token = await TokenFactory.deploy(admin.address, INITIAL_SUPPLY);
    await token.waitForDeployment();
  });


  it("1. Should initialize with correct name, symbol, and total supply", async function () {
    expect(await token.name()).to.equal("Image Verification Token");
    expect(await token.symbol()).to.equal("IVT");
    expect(await token.totalSupply()).to.equal(INITIAL_SUPPLY);
  });

  it("2. Should assign initial supply to the admin account", async function () {
    const adminBalance = await token.balanceOf(admin.address);
    expect(adminBalance).to.equal(INITIAL_SUPPLY);
  });


  it("3. Should allow admin/minter to mint new tokens and emit TokensMinted", async function () {
    const mintAmount = ethers.parseEther("5000");

    await expect(token.connect(admin).mint(user.address, mintAmount))
      .to.emit(token, "TokensMinted")
      .withArgs(user.address, mintAmount);

    expect(await token.balanceOf(user.address)).to.equal(mintAmount);
  });

  it("4. Should revert when non-minter attempts to mint tokens", async function () {
    const mintAmount = ethers.parseEther("1000");

    await expect(
      token.connect(user).mint(user.address, mintAmount)
    ).to.be.revertedWithCustomError(token, "AccessControlUnauthorizedAccount");
  });

  it("5. Should allow users to transfer tokens and emit Transfer", async function () {
    const transferAmount = ethers.parseEther("1000");

    await expect(token.connect(admin).transfer(user.address, transferAmount))
      .to.emit(token, "Transfer")
      .withArgs(admin.address, user.address, transferAmount);

    expect(await token.balanceOf(user.address)).to.equal(transferAmount);
  });

  it("6. Should revert transfer when sender balance is insufficient", async function () {
    const excessiveAmount = ethers.parseEther("100");

    await expect(
      token.connect(user).transfer(admin.address, excessiveAmount)
    ).to.be.revertedWithCustomError(token, "ERC20InsufficientBalance");
  });

  it("7. Should throw ZeroAddress or InvalidAmount on mint and burn", async function () {
    const TokenFactory = await ethers.getContractFactory("SystemToken");

    await expect(
      TokenFactory.deploy(ethers.ZeroAddress, INITIAL_SUPPLY)
    ).to.be.revertedWithCustomError(token, "ZeroAddress");

    await expect(
      token.connect(admin).mint(ethers.ZeroAddress, ethers.parseEther("100"))
    ).to.be.revertedWithCustomError(token, "ZeroAddress");

    await expect(
      token.connect(admin).mint(user.address, 0)
    ).to.be.revertedWithCustomError(token, "InvalidAmount");

    await expect(
      token.connect(admin).burn(ethers.ZeroAddress, ethers.parseEther("100"))
    ).to.be.revertedWithCustomError(token, "ZeroAddress");

    await expect(
      token.connect(admin).burn(user.address, 0)
    ).to.be.revertedWithCustomError(token, "InvalidAmount");
  });

  it("8. Should allow authorized caller to burn tokens and emit TokensBurned", async function () {
    const burnAmount = ethers.parseEther("500");
    await token.connect(admin).transfer(user.address, burnAmount);

    await expect(token.connect(admin).burn(user.address, burnAmount))
      .to.emit(token, "TokensBurned")
      .withArgs(user.address, burnAmount);

    expect(await token.balanceOf(user.address)).to.equal(0);
  });
  
  
});