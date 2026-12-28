import { buildModule } from "@nomicfoundation/hardhat-ignition/modules";

export default buildModule("ImageVerificationSystem", (m) => {
  const deployer = m.getAccount(0);

  const initialSupply = m.getParameter("initialSupply", 1_000_000n * 10n ** 18n);

  const systemToken = m.contract("SystemToken", [deployer, initialSupply]);

  const staking = m.contract("Staking", [deployer, systemToken]);

  const verificationRegistry = m.contract("VerificationRegistry", [deployer, deployer]);

  const registryRole = m.staticCall(staking, "REGISTRY_ROLE", []);
  m.call(staking, "grantRole", [registryRole, deployer]);

  return { systemToken, staking, verificationRegistry };
});
