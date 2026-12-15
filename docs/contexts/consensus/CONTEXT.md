# consensus context contract

## Responsibility

Define the Lotus protocol and decide whether a block, transaction, or script is valid. This
context is the reference implementation of the consensus rules; every other context consumes its
verdicts and never produces them.

## Owns

`src/consensus/` (params, activation, merkle, tx check and verify, chain anchor, split marker),
`src/pow/` (ASERT and difficulty), `src/validation.cpp` and `src/validationinterface.*`
(chainstate, `ConnectBlock`), `src/primitives/` (header, block, transaction), `src/script/`
(interpreter, sighash types), `src/policy/`, `src/miner.cpp` (block templates), and
`src/addresses/` (the `lotus` address encoding).

## Invariants

- The header is 160 bytes with a three-layer SHA-256 hash; nothing may weaken that binding.
- Every block commits to the anchor: the last block of the previous epoch, read from the chain,
  never compiled in.
- The block reward follows `GetBlockSubsidy`, and the miner fund outputs are mandatory and ordered
  in the coinbase; a violation is `bad-cb-minerfund`.
- A consensus rule activates by MTP at the time recorded in `Consensus::Params` and at no other
  point; the `Is...Enabled` predicates in `src/consensus/activation.*` switch the rule set.
- Every input commits with `SIGHASH_FORKID`; `SIGHASH_LOTUS` is the Taproot signature mode from
  the 2nd Samuel activation.

## Contracts

Provides to `net`, `rpc`, `wallet`, and `qt`: block validity verdicts, activation state, block
templates, and the address encoding. Requires from other contexts: nothing; consensus stays
self-contained by design.

## Open questions

None. Consensus changes are release-scoped, reviewed by the Steward, and out of scope for
documentation and tooling passes.
