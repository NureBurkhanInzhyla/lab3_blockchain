// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.34;
import "@openzeppelin/contracts/access/AccessControl.sol";
import "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/// @title Staking
/// @dev Staking contract with reward and slashing mechanism for verification nodes.

contract Staking is AccessControl, ReentrancyGuard {
    bytes32 public constant REGISTRY_ROLE = keccak256("REGISTRY_ROLE");

    IERC20 public immutable systemToken;
    address public registryAddress;

    mapping(address => uint256) public stakes;

    event StakeDeposited(address indexed node, uint256 amount);
    event NodeSlashed(address indexed node, uint256 penalty);
    event NodeRewarded(address indexed node, uint256 reward);
    event StakeWithdrawn(address indexed node, uint256 amount);
    event RegistryAddressUpdated(address indexed oldAddress, address newAddress);

    error TransferFailed();
    error ZeroAddress();
    error InsufficientStake(uint256 available, uint256 required);
    error UnauthorizedAccess();

    modifier onlyRegistry(){
        if (msg.sender != registryAddress && !hasRole(REGISTRY_ROLE, msg.sender)) {
            revert UnauthorizedAccess();
        }
        _;
    }

    /// @notice Initializes the staking contract with admin and token addresses.
    /// @param admin Admin address.
    /// @param tokenAddress SystemToken contract address.
    constructor(address admin, address tokenAddress) {
        if (admin == address(0) || tokenAddress == address(0)) revert ZeroAddress();

        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        systemToken = IERC20(tokenAddress);
    }


    /// @notice Updates the authorized verification registry address.
    /// @param newRegistry New registry contract address.
    function setRegistryAddress(address newRegistry) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (newRegistry == address(0)) revert ZeroAddress();
        address oldRegistry = registryAddress;
        registryAddress = newRegistry;

        emit RegistryAddressUpdated(oldRegistry, newRegistry);
    }


    /// @notice Deposits tokens as collateral stake for the caller.
    /// @param amount Amount of tokens to stake.
    function depositStake(uint256 amount) external nonReentrant{
        if (amount == 0) revert InsufficientStake(amount, 1);

        stakes[msg.sender] += amount;
        emit StakeDeposited(msg.sender, amount);

        bool success = systemToken.transferFrom(msg.sender, address(this), amount);
        if (!success) revert TransferFailed();
    }

    /// @notice Deposits tokens as collateral stake for the caller.
    /// @param amount Amount of tokens to stake.
    function withdrawStake(uint256 amount) external nonReentrant{
        uint256 currentStake = stakes[msg.sender];
        if (currentStake < amount || amount == 0) {
            revert InsufficientStake(currentStake, amount);
        }

        stakes[msg.sender] -= amount;
        emit StakeWithdrawn(msg.sender, amount);

        bool success = systemToken.transfer(msg.sender, amount);
        if (!success) revert TransferFailed();

    }

    /// @notice Transfers a token reward to a verified node.
    /// @param node Node address receiving the reward.
    /// @param reward Amount of reward tokens.
    function rewardNode(address node, uint256 reward) external onlyRegistry {
        if (node == address(0)) revert ZeroAddress();

        emit NodeRewarded(node, reward);

        bool success = systemToken.transfer(node, reward);
        if (!success) revert TransferFailed();

    }

    /// @notice Slashes a portion of a node's stake upon tamper detection.
    /// @param node Address of the compromised node.
    /// @param penalty Amount of stake to deduct.
    function slashNode(address node, uint256 penalty) external onlyRegistry {
        if (node == address(0)) revert ZeroAddress();

        uint256 currentStake = stakes[node];
        uint256 actualPenalty = penalty > currentStake ? currentStake : penalty;

        if (actualPenalty == 0) revert InsufficientStake(currentStake, penalty);

        stakes[node] -= actualPenalty;
        emit NodeSlashed(node, actualPenalty);
    }
}