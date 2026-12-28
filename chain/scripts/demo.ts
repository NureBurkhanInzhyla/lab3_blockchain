import { network } from "hardhat";
import { MerkleTree } from "merkletreejs";
import keccak256 from "keccak256";

const { ethers } = await network.create();

async function main() {
  const REGISTRY_ADDRESS = "0xdc86c78C7CA7EA0ff40A931A2d9EA6C43F72c193";
  const [deployer] = await ethers.getSigners();
  const registry = await ethers.getContractAt("VerificationRegistry", REGISTRY_ADDRESS, deployer);

  const blocks = [Buffer.from("Header"), Buffer.from("Valid_Payload"), Buffer.from("Footer")];
  const leaves = blocks.map((b) => keccak256(b));
  const tree = new MerkleTree(leaves, keccak256, { sortPairs: true });
  const root = "0x" + tree.getRoot().toString("hex");
  const proof = tree.getHexProof("0x" + leaves[1].toString("hex"));

  const goodCid = "bafkreigood" + Date.now();
  await (await registry.registerImage(goodCid, root, deployer.address)).wait();
  
  const validLeaf = "0x" + leaves[1].toString("hex");
  await (await registry.verifyMerkleProof(goodCid, proof, validLeaf)).wait();
  console.log(`${goodCid} -> Status:`, (await registry.images(goodCid)).status.toString()); 


  const badCid = "bafkreibad" + Date.now();
  await (await registry.registerImage(badCid, root, deployer.address)).wait();

  const corruptedLeaf = "0x" + keccak256(Buffer.from("HACKED_PAYLOAD")).toString("hex");
  console.log(`Sending corrupted proof for ${badCid}...`);
  await (await registry.verifyMerkleProof(badCid, proof, corruptedLeaf)).wait();
  console.log(`${badCid} -> Status:`, (await registry.images(badCid)).status.toString()); 
  
  console.log("Done! Now wait for oracle-mock terminal slash the node and restore the image.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});