import { buildModule } from "@nomicfoundation/hardhat-ignition/modules";

export default buildModule("ImageVerificationSystemV2", (m) => {
    const admin = m.getAccount(0);
    const oracle = process.env.ORACLE_ADDRESS;

    if (!oracle) {
        throw new Error("Oracle address is missing");
    }

    const verificationRegistry = m.contract(
        "VerificationRegistry",
        [admin, oracle]
    );

    return { verificationRegistry };
});