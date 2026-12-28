// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.34;
import "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import "@openzeppelin/contracts/access/AccessControl.sol";


/// @title SystemToken
/// @dev Standard ERC20 token implementation using OpenZeppelin building blocks.
contract SystemToken is ERC20, AccessControl{
    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");
    bytes32 public constant BURNER_ROLE = keccak256("BURNER_ROLE");

    error ZeroAddress();
    error InvalidAmount();

    event TokensMinted(address indexed recipient, uint256 amount);
    event TokensBurned(address indexed sender, uint256 amount);

    
    /// @notice Initializes the token, grants roles to admin, and mints initial supply.
    /// @param admin Admin address.
    /// @param initialSupply Initial token amount minted to admin.
    constructor(
        address admin, 
        uint256 initialSupply
    ) ERC20("Image Verification Token", "IVT") {
        if (admin == address(0)) revert ZeroAddress();

        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(MINTER_ROLE, admin);
        _grantRole(BURNER_ROLE, admin);

        if (initialSupply > 0) {
            _mint(admin, initialSupply);
            emit TokensMinted(admin, initialSupply);
        }
    }

    /// @notice Mints new tokens to a recipient.
    /// @param recipient Address receiving the tokens.
    /// @param amount Amount of tokens to mint.
    function mint(address recipient, uint256 amount) external onlyRole(MINTER_ROLE) {
        if (recipient == address(0)) revert ZeroAddress();
        if (amount == 0) revert InvalidAmount();

        _mint(recipient, amount);
        emit TokensMinted(recipient, amount);
    }
    
    /// @notice Burns tokens from a specified account.
    /// @param from Address whose tokens are burned.
    /// @param amount Amount of tokens to burn.
    function burn(address from, uint256 amount) external onlyRole(BURNER_ROLE) {
        if (from == address(0)) revert ZeroAddress();
        if (amount == 0) revert InvalidAmount();

        _burn(from, amount);
        emit TokensBurned(from, amount);
    }
}
