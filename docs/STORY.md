# lotusd: the human story

> The core full node and reference implementation of Lotus consensus, and the repository where the network's rules are defined (source: README.md).

## Purpose

`lotusd` is the core full node for the Lotus (XPI) network. It validates and relays blocks, maintains the UTXO set, serves RPC, REST, ZMQ, and NNG interfaces, builds block templates for miners, and ships a wallet and desktop GUI (source: README.md). Lotus's own changes are the 160-byte header and epoch anchor, the difficulty-based subsidy, `SIGHASH_LOTUS` and Taproot, and the `lotus_` address encoding, documented against the source in `doc/chain-mechanics.md` (source: README.md; doc/chain-mechanics.md).

## Who it serves

- Miners, through block templates and the consensus rules that validate their blocks (source: README.md; docs/contexts/consensus/CONTEXT.md).
- Wallet and GUI users, through the bundled wallet and Qt desktop application (source: README.md; docs/CONTEXT_MAP.md).
- Out-of-process consumers, through JSON-RPC, REST, ZMQ, and NNG interfaces (source: README.md; docs/CONTEXT_MAP.md).
- The Lotusia network, as its core full node (source: README.md).

## Non-negotiables

- The block header is 160 bytes with a three-layer SHA-256 hash; the binding may not be weakened (source: docs/contexts/consensus/CONTEXT.md; doc/chain-mechanics.md).
- Every block commits to the anchor: the last block of the previous epoch, read from the chain and never compiled in (source: docs/contexts/consensus/CONTEXT.md).
- The block reward follows `GetBlockSubsidy`, and the miner fund outputs are mandatory and ordered in the coinbase; a violation is `bad-cb-minerfund` (source: docs/contexts/consensus/CONTEXT.md; docs/UBIQUITOUS_LANGUAGE.md).
- A consensus rule activates by median time past at the time recorded in `Consensus::Params` and at no other point (source: docs/contexts/consensus/CONTEXT.md).
- Replay protection uses `CHAIN_FORK_ID = 0x4c4f54`, the split marker, and the chain anchor, gated at the 2nd Kings activation time (source: D-019; D-021; docs/UBIQUITOUS_LANGUAGE.md; docs/adrs/README.md).
- Consensus changes state their activation point and cover both sides of the boundary; they are never part of docs or tooling work (source: AGENTS.md).
- The tree builds only with gcc-14/g++-14 (source: AGENTS.md; README.md).
- The repository carries the MIT license with the upstream Bitcoin developers notice; forked trees keep their upstream license (source: COPYING; D-018).

## Scope

In scope: consensus rules, block and transaction validation, proof of work, P2P networking and relay, the wallet, the Qt GUI, RPC/REST/ZMQ/NNG interfaces, block templates, and the `lotus` address encoding (source: README.md; docs/CONTEXT_MAP.md).

Out of scope: the wallet is an optional node component and never participates in consensus decisions (source: docs/contexts/wallet/CONTEXT.md).

## Why, and where its record lives

- The consensus rules are defined in this repository and documented against the source in `doc/chain-mechanics.md` (source: README.md; doc/chain-mechanics.md).
- Replay protection for the 2nd Kings split is recorded as the chain-specific fork id plus the split marker and chain anchor (source: D-019; D-021).
- The consensus rules and their implementing functions are indexed in `doc/chain-mechanics.md` and the consensus context contract (source: doc/chain-mechanics.md; docs/contexts/consensus/CONTEXT.md).
- ADR 004 is referenced by the code but its record is not present under this repository's `docs/adrs/` (source: docs/adrs/README.md).
