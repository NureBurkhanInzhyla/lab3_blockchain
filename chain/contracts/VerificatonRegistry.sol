// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.34;
import "@openzeppelin/contracts/utils/cryptography/MerkleProof.sol";
import "@openzeppelin/contracts/access/AccessControl.sol";
import "@openzeppelin/contracts/utils/Pausable.sol";

enum ImageStatus{
  Registered,
  Verified,
  Tampered,
  Restored,
  Failed
}

struct ImageRecord{
  bytes32 merkleRoot;
  string restoredCID;
  uint256 psnr;
  uint256 ssim;
  ImageStatus status;
  address storageNode;
  string modelVersion;    
  bytes32 dataHash;
}

error UnknownModelVersion();

/**
* @title VerificationRegistry
* @notice Registry for verifying off-chain (IPFS) image integrity and recording neural restoration outcomes.
* @dev Uses Merkle trees for block-level data verification and OpenZeppelin AccessControl for role-based permissions.
*/
contract VerificationRegistry is AccessControl, Pausable{
  bytes32 public constant ORACLE_ROLE = keccak256("ORACLE_ROLE");

  mapping(string => ImageRecord) public images; 
  mapping(string => bool) public registeredModels;

  event TamperDetected(string cid);
  event RestorationCompleted(string indexed cid, string restoredCID, uint256 psnr, uint256 ssim, string modelVersion, bytes32 dataHash);
  event ImageVerified(string indexed cid);
  event RestorationFailed(string indexed cid, uint256 psnr);
  event OracleAddressUpdated(address indexed oldAddress, address newAddress);
  event ImageRegistered(string indexed cid, bytes32 merkleRoot, address storageNode);

  error ImageExists();
  error ImageNotFound();
  error InvalidImageStatus(ImageStatus status);
  error ZeroAddress();
  

  /**
  * @notice Initializes the registry contract and assigns initial admin and oracle roles.
  * @param admin Address of the contract administrator.
  * @param oracle Address of the off-chain restoration oracle.
  */
  constructor(address admin, address oracle) {
    if (admin == address(0) || oracle == address(0)) revert ZeroAddress();

      _grantRole(DEFAULT_ADMIN_ROLE, admin);
      _grantRole(ORACLE_ROLE, oracle);
    }


  /**
  * @notice Registers an image CID with its Merkle root and storage node.
  * @param cid IPFS Content Identifier.
  * @param merkleRoot Root hash of image data blocks.
  * @param storageNode Responsible storage node address.
  */
  function registerImage(string calldata cid, bytes32 merkleRoot, address storageNode) external whenNotPaused {
    if (images[cid].merkleRoot != bytes32(0)) {
      revert ImageExists();
    }

    images[cid] = ImageRecord({
        merkleRoot: merkleRoot,
        restoredCID: "",
        psnr: 0,
        ssim: 0,
        status: ImageStatus.Registered,
        storageNode: storageNode,
        modelVersion: "",
        dataHash: bytes32(0)
    });

    emit ImageRegistered(cid, merkleRoot, storageNode);  
  }

  /**
     * @notice Verifies an image block against its stored Merkle root.
  */
  function verifyMerkleProof(string calldata cid, bytes32[] calldata proof, bytes32 leaf) public returns (bool){
    ImageRecord storage record = images[cid];
    if (record.merkleRoot == bytes32(0)) {
      revert ImageNotFound();
    }

    if (
        record.status != ImageStatus.Registered &&
        record.status != ImageStatus.Verified
    ) {
        revert InvalidImageStatus(record.status);
    }

    bytes32 root = record.merkleRoot;
    bool isValid = MerkleProof.verify(proof, root, leaf);

    if (isValid) {
        record.status = ImageStatus.Verified;
        emit ImageVerified(cid);
    } else {
        record.status = ImageStatus.Tampered;
        emit TamperDetected(cid);
    }

    return isValid;
  }
  
  /**
  * @notice Records image restoration metrics and updates status.
  * @param cid Original IPFS Content Identifier.
  * @param psnr PSNR metric (scaled by 100).
  * @param ssim SSIM metric (scaled by 1000).
  * @param restoredCID Restored image IPFS CID.
  * @param modelVersion ML model version used.
  * @param dataHash Hash of restoration input data.
  */
  function recordRestorationResult(string calldata cid, uint256 psnr, uint256 ssim, string calldata restoredCID, string calldata modelVersion, bytes32 dataHash) public onlyRole(ORACLE_ROLE){
    ImageRecord storage record = images[cid];
    if (record.merkleRoot == bytes32(0)) {
      revert ImageNotFound();
    }
    if (record.status != ImageStatus.Tampered) {
      revert InvalidImageStatus(record.status);
    }

    if (!registeredModels[modelVersion]) {
      revert UnknownModelVersion();
    }

    record.psnr = psnr;
    record.ssim = ssim;
    record.modelVersion = modelVersion;
    record.dataHash = dataHash;

    if(psnr >= 2500){
      record.status = ImageStatus.Restored;
      record.restoredCID = restoredCID;

      emit RestorationCompleted(cid, restoredCID, psnr, ssim, modelVersion, dataHash);
    }
    else {
      record.status = ImageStatus.Failed;
      emit RestorationFailed(cid, psnr);
    }
  }

  /**
  * @notice Replaces the active oracle address.
  * @param oldOracle Current oracle address.
  * @param newOracle New oracle address.
  */
  function updateOracleAddress(address oldOracle, address newOracle) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (newOracle == address(0)) revert ZeroAddress();

        _revokeRole(ORACLE_ROLE, oldOracle);
        _grantRole(ORACLE_ROLE, newOracle);

        emit OracleAddressUpdated(oldOracle, newOracle);
    }

    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _pause();
    }

    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _unpause();
    }

    function registerModel(string calldata modelVersion) external onlyRole(DEFAULT_ADMIN_ROLE)
    {
        registeredModels[modelVersion] = true;
    }

}
