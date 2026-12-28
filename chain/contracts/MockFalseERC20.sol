// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.34;

contract MockFalseERC20 {
    function transfer(address, uint256) external pure returns (bool) {
        return false;
    }

    function transferFrom(address, address, uint256) external pure returns (bool) {
        return false;
    }
}