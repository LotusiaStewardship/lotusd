# Ubiquitous language

A term appears here only when the code, its tests, and the documentation agree on one meaning. The
source references are the authority.

| Term | Meaning | Notes |
|---|---|---|
| Lotus (XPI) | The currency and network `lotusd` implements. | `LOTUS = 1'000'000 * SATOSHI` in `src/amount.h`; six decimal places. |
| Epoch | 5040 consecutive blocks; every block commits to the last block of the previous epoch. | `EPOCH_NUM_BLOCKS` in `src/primitives/block.h`. |
| Anchor | The hash a block commits to: the previous epoch's last block. Read from the chain, never compiled in. | `chainAnchorHeight` in `src/consensus/params.h`, `src/consensus/chain_anchor.cpp`; ADR 004 rule 2. |
| Split marker | A fixed output ending every non-coinbase transaction: the marker script with a value of -2 satoshis. | `src/consensus/split_marker.h`; ADR 004 rule 1, active at the 2nd Kings gate. |
| ASERT | The difficulty algorithm: 120 s target spacing, 2-day half-life, retargeted every block. | `nPowTargetSpacing` and `nDAAHalfLife` in `src/chainparams.cpp`; `src/pow/`. |
| Miner fund | The mandatory coinbase outputs paying the epoch's consensus address set. | `GetMinerFundRequiredOutputs` in `ConnectBlock`; violation is `bad-cb-minerfund`. |
| Difficulty-based subsidy | The block reward grows with the logarithm of difficulty instead of a halving schedule. | `GetBlockSubsidy` in `src/validation.cpp`, gated by `enableDifficultyBasedSubsidy`. |
| SIGHASH_FORKID | Signature hash mode used on every input, committing the input's amount. | Value `0x40` in `src/script/sighashtype.h`. |
| SIGHASH_LOTUS | Signature hash mode for Lotus Taproot spends. | Value `0x60`; enabled at the 2nd Samuel activation. |
| Upgrade | An MTP-gated consensus change, named for a book of the Bible. | `Is...Enabled` predicates in `src/consensus/activation.*`; times in `src/consensus/params.h`. |
| Lotus address | The network address encoding: token `lotus`, scheme `payto`, mainnet network byte `_`. | `src/addresses/xaddress.*`. |
| UTXO | Unspent transaction output, tracked in the coins database. | `src/coins.*`. |
| Regtest | The local, scriptable test chain. | The only chain where exploit proofs may run; see `DISCLOSURE_POLICY.md`. |
