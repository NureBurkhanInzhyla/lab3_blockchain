import { expect } from "chai";
import { network } from "hardhat";
import { MerkleTree } from "merkletreejs";
import keccak256 from "keccak256";

const { ethers } = await network.create();
describe("Off-Chain Storage & Integrity Verification", function () {
  let registry: any;
  let admin: any;
  let oracle: any;
  let user: any;
  let node:any;

  const ipfsCID = "bafkreihptxjg6w2lfc5fi3pkaz3g7l6d5v5gy7dzefn5d7vfmhcpkoehha";

  const originalFileBlocks = [
    Buffer.from("Header_Metadata_Segment"),
    Buffer.from("RGB_Payload_Block_1"),
    Buffer.from("RGB_Payload_Block_2"),
    Buffer.from("Footer_EOF_Segment")
  ];

  let merkleTree: MerkleTree;
  let merkleRoot: string;
  let leaves: Buffer[];

  beforeEach(async function () {
    [admin, oracle, node, user] = await ethers.getSigners();

    const RegistryFactory = await ethers.getContractFactory("VerificationRegistry");
    registry = await RegistryFactory.deploy(admin.address, oracle.address);

    leaves = originalFileBlocks.map((block) => keccak256(block));
    merkleTree = new MerkleTree(leaves, keccak256, { sortPairs: true });
    merkleRoot = "0x" + merkleTree.getRoot().toString("hex");

    await registry.connect(user).registerImage(ipfsCID, merkleRoot, node.address);
  });

  it("True File will pass", async function () {
    const validLeaf = "0x" + keccak256(originalFileBlocks[1]).toString("hex");
    const validProof = merkleTree.getHexProof(leaves[1]);

    await expect(registry.verifyMerkleProof(ipfsCID, validProof, validLeaf))
      .to.emit(registry, "ImageVerified")
      .withArgs(ipfsCID);

    const record = await registry.images(ipfsCID);
    expect(record.status).to.equal(1);
  });

  it("Tamper will be detected", async function () {
    const tamperedBlock = Buffer.from("MODIFIED_RGB_PAYLOAD_BLOCK_1");
    const tamperedLeaf = "0x" + keccak256(tamperedBlock).toString("hex");

    const originalProof = merkleTree.getHexProof(leaves[1]);

    await expect(registry.verifyMerkleProof(ipfsCID, originalProof, tamperedLeaf))
      .to.emit(registry, "TamperDetected")
      .withArgs(ipfsCID);

    const record = await registry.images(ipfsCID);
    expect(record.status).to.equal(2);
  });
});