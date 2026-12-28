import { network } from "hardhat";
import { MerkleTree } from "merkletreejs";
import keccak256 from "keccak256";

const { ethers } = await network.create();

async function main() {
  const TOKEN_ADDRESS = "0x9BabA219d53590fEa549459778ba63180123a479";
  const STAKING_ADDRESS = "0x3f28Da53B8a53957755cED9202c9946FD08B2dD7";
  const REGISTRY_ADDRESS = "0xdc86c78C7CA7EA0ff40A931A2d9EA6C43F72c193";

  const [deployer] = await ethers.getSigners();
  const token = await ethers.getContractAt("SystemToken", TOKEN_ADDRESS, deployer);
  const registry = await ethers.getContractAt("VerificationRegistry", REGISTRY_ADDRESS, deployer);
  const staking = await ethers.getContractAt("Staking", STAKING_ADDRESS, deployer);
  
  const poolTx = await token.transfer(STAKING_ADDRESS, ethers.parseEther("10000"));
  await poolTx.wait();

  const blocks = [
    Buffer.from("Header_Segment"),
    Buffer.from("Payload_Block_1"),
    Buffer.from("Payload_Block_2"),
    Buffer.from("Footer_Segment"),
  ];
  const leaves = blocks.map((b) => keccak256(b));
  const tree = new MerkleTree(leaves, keccak256, { sortPairs: true });
  const merkleRoot = "0x" + tree.getRoot().toString("hex");

  const stakeAmount = ethers.parseEther("1000");
  const approveTx = await token.approve(STAKING_ADDRESS, stakeAmount);
  await approveTx.wait();

  const stakeTx = await staking.depositStake(stakeAmount);
  await stakeTx.wait();

  const sampleCid = "bafkreiseed" + Date.now();
  const regTx = await registry.registerImage(sampleCid, merkleRoot, deployer.address);
  await regTx.wait();

  console.log(`Registered CID: ${sampleCid}`);
  console.log(`Merkle Root: ${merkleRoot}`);
  console.log(`Storage Node: ${deployer.address}`);
  console.log("Seeding completed successfully.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});