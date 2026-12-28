import { network } from "hardhat";

const { ethers } = await network.create();

async function main() {
    const REGISTRY_ADDRESS = "0xdc86c78C7CA7EA0ff40A931A2d9EA6C43F72c193";
    const STAKING_ADDRESS = "0x3f28Da53B8a53957755cED9202c9946FD08B2dD7";

    const [oracle] = await ethers.getSigners();
    const registry = await ethers.getContractAt("VerificationRegistry", REGISTRY_ADDRESS, oracle);
    const staking = await ethers.getContractAt("Staking", STAKING_ADDRESS, oracle);

    console.log(`Oracle started (${oracle.address}). Listening for TamperDetected...`);

    const filter = registry.filters.TamperDetected();

    registry.on(filter, async (payload: any) => {
        try {
            const tx = await payload.log.getTransaction();
            const parsed = registry.interface.parseTransaction({ data: tx.data });
            const cid: string = parsed!.args[0];

            console.log(`Tamper detected for CID: ${cid}`);

            const record = await registry.images(cid);

            const penalty = ethers.parseEther("200");
            console.log(`Slashing node ${record.storageNode}...`);
            const slashTx = await staking.slashNode(record.storageNode, penalty);
            await slashTx.wait();

            const restoredCid = "QmRestoredStub" + Date.now();
            const dataHash = ethers.keccak256(ethers.toUtf8Bytes(cid + "_restored"));

            console.log(`Recording restoration result for ${cid}...`);
            const restoreTx = await registry.recordRestorationResult(
                cid,
                3150,
                945,
                restoredCid,
                "PConv-Stub-v1.0",
                dataHash
            );
            await restoreTx.wait();

            console.log(`Image restored! New CID: ${restoredCid}`);
        } 
        catch (err) {
            console.error("Oracle processing failed:", err);
        }
    });

    await new Promise(() => {});
}

main().catch((error) => {
    console.error(error);
    process.exitCode = 1;
});