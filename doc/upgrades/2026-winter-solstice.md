# Winter Solstice 2026 Network Upgrade

**Version:** 12.2.0 (required for the boundary)
**Activation Date:** December 21, 2026 at 20:50:00 UTC (mainnet)
**Epoch Name:** 2nd Kings
**Activation Timestamp:** 1797886200

## Overview

The Winter Solstice 2026 upgrade continues Lotus's biannual protocol
upgrade cadence in the **2nd Kings** epoch and completes the epoch's
consensus work with three rules for two-way replay separation: the
**split marker**, the **chain anchor**, and the **`SIGHASH_NONE` /
`SIGHASH_SINGLE` refusal**. Every wallet, explorer, miner and signer
must run **12.2.0 or later** across the boundary.

This branch activates the 2nd Kings epoch on mainnet, testnet, and
regtest; carries the miner fund payout rules and required addresses for
the epoch; replaces the global replay-protection transform with the
chain-specific `CHAIN_FORK_ID` and activates it at 2nd Kings; restores
the strict coinbase-height commitment; and adds the split marker, chain
anchor and sighash refusal at the same boundary.

## Key Changes

### 1. Split Marker

Every non-coinbase transaction ends with one fixed output: the **marker
script**, value **-2 satoshis**.

- The marker script is
  `76a9143cef0aa1e78a891f8aa34e08831605e085fbc67488ac`
  (`OP_DUP OP_HASH160 <payload> OP_EQUALVERIFY OP_CHECKSIG`, the
  standard P2PKH shape, 25 bytes).
- The value is `-2` and not `-1` because `CTxOut::SetNull()` uses `-1`.
- The marker is the last output, after change. It adds **34 bytes** to
  every transaction.
- The marker is excluded from every value sum and is never a coin: it
  never enters the UTXO set, `gettxout` returns nothing at its outpoint,
  and no balance counts it.
- The coinbase never carries the marker script — any position, any
  value is rejected.
- **Shape rules activate at the gate.** Before the instant, nothing
  checks where a marker-script output sits or what it is worth: such an
  output is an ordinary output, and nodes connect across the activation
  without stalling. From the instant, the marker script may appear only
  as the last output with exactly `-2`
  (`bad-txns-split-marker`); every other negative output stays invalid
  at every height (`bad-txns-vout-negative`).
- Implementation: `src/consensus/split_marker.h`,
  `src/consensus/tx_check.cpp`, `src/consensus/tx_verify.cpp`.

### 2. Chain Anchor

Every signature hash made after the gate is the replay-protection
preimage followed by the 32-byte hash of this chain's block at the
**anchor height**:

| Chain | Anchor height | Anchor block |
|---|---|---|
| Mainnet | `1428771` | `00000000004111e12901565a58cf742179df60679dba1c47696ba0cff0f6927c` |
| Testnet | `0` (genesis) | the testnet genesis hash |
| Regtest | `0` (genesis) | the regtest genesis hash |

- The anchor is **read from the chain, not compiled in**: a node running
  this code on another chain commits that chain's own block, and
  signatures made here still fail there.
- Signers hold the anchor as a network constant; `lotus-tx` takes it
  explicitly as `-chainanchor=<hash>`.
- A node that has not yet observed the anchor block refuses to sign
  rather than commit a zero anchor.
- Implementation: `src/consensus/chain_anchor.h`, `SeedChainAnchor` in
  `src/validation.cpp`, `SCRIPT_ENABLE_CHAIN_ANCHOR` in
  `src/script/interpreter.cpp`.

### 3. SIGHASH_NONE / SIGHASH_SINGLE Refusal

From the gate, `SIGHASH_NONE` and `SIGHASH_SINGLE` are refused — with
or without `ANYONECANPAY` — at the sighash dispatch and at every signing
surface (wallet, RPC, `lotus-tx`), with a shared error naming the rule.

- A signature under either hash type still verifies after the marker is
  deleted, so anyone could strip the marker from such a transaction and
  hand the bare transaction to another chain. Refusing the two types is
  what makes the marker unstrippable.
- `SIGHASH_ALL` and `SIGHASH_ALL|ANYONECANPAY` remain usable: they
  commit every output, marker included.

### 4. 2nd Kings Epoch Activation

**Technical Details:**

- Adds `IsSecondKingsEnabled` to `src/consensus/activation.h` /
  `activation.cpp`.
- Activation is determined by Median Time Past (MTP), consistent with
  prior Lotus upgrades.
- Mainnet activation timestamp: `1797886200` (2026-12-21 20:50 UTC).
- Testnet epoch activation: mainnet minus 21 days. The split marker,
  chain anchor and refusal take their own later testnet instant, MTP
  `1796849400` (2026-12-09 20:50 UTC), because the epoch gate passed on
  testnet before these rules could ship.
- Regtest activation timestamp: same as mainnet.

### 5. Miner Fund Address Set Update for 2nd Kings

**Technical Details:**

- Registers the 2nd Kings miner fund address set in
  `src/consensus/addresses.h`.
- Final 2nd Kings address is:
  - `lotus_16PSJPVHNWEF4t1nSFefhth6HAtqn6oripT4k9iNv`
- The address set is finalized in the activation commit.

**Benefits:**

- Establishes the consensus-required payout destination for the 2nd
  Kings epoch.
- Ensures miners and validating nodes enforce the same coinbase output.

### 6. Miner Fund Payout Mode

- 2nd Kings uses the **fan-out** payout mode with a single address.
- With one address, fan-out and cycling are equivalent; the coinbase is
  byte-identical.
- Implemented in `GetMinerFundRequiredOutputs()` via
  `BuildOutputsFanOut()` for `secondKings`.

### 7. Chain-Specific Replay Protection (2nd Kings)

- Introduces `CHAIN_FORK_ID = 0x4c4f54` in `src/script/sighashtype.h`.
- `SignatureHash` commits that value whenever
  `SCRIPT_ENABLE_REPLAY_PROTECTION` is set, replacing the global
  `forkValue ^ 0xdead | 0xff0000` transform.
- The default activation point is `secondKingsActivationTime` (MTP
  `1797886200`). `-replayprotectionactivationtime` remains the
  testnet/regtest override.
- Signing surfaces apply the active fork id to the sighash type
  (`GetChainForkId()` / `interfaces::Chain::getChainForkId()`).
- The transform runs before algorithm dispatch, so it covers legacy,
  BIP143 and `SIGHASH_LOTUS` signatures, including taproot spends.
- The old `0xffdead` value is no longer valid once the chain id is
  active.

### 8. Coinbase Height Commitment Re-tightening

- Restores the strict canonical coinbase check (`OP_RETURN` followed by
  the `logos` prefix and the serialized block height).
- Applies at every height after genesis, not from the 2nd Kings
  activation: every block on the chain from height 1 already carries the
  canonical form, so the restored rule rejects no historical block.
- Mining software that builds its own coinbase must emit this form;
  `getblocktemplate` and the built-in miner already do.

## What This Means For You

### Every transaction is 34 bytes larger

From the gate, every wallet-created transaction carries the marker as
its final output: 34 serialized bytes. Fee estimation in 12.2.0 already
accounts for it; older fee estimates understate size by 34 bytes.

### Transactions signed before the gate are not covered

Signatures made before the activation commit no anchor and keep their
pre-activation meaning. The split marker, chain anchor and refusal
protect transactions signed from the activation onward; completing any
pre-signed transaction spending or being spent across the boundary
should be done before the instant, and pre-signed transactions cannot be
extended with a marker after signing — a signature commits the outputs
it was made under.

### Signers and indexers must recognise the marker

Hardware wallets, PSBT signers, explorers and indexers will see one
additional output per transaction after the gate: the marker script with
`-2` satoshis. It must be rendered as-is (a `-0.000002` output), never
counted toward balances, and never listed as spendable. A signer that
re-derives or re-orders outputs will produce transactions the chain
rejects; the marker must stay the final output.

### The shape rules start at the gate

Before the instant, marker-shaped outputs are ordinary outputs and no
node checks their position or value; historical transactions are
unaffected. From the instant, a transaction carrying the marker script
anywhere but the exact final position and value is invalid
(`bad-txns-split-marker`), and a transaction without the marker is
invalid (`bad-txns-split-marker-missing`).

## Implementation Details

### Activation Parameters

- `splitMarkerActivationTime` added to `Consensus::Params`
- Mainnet: `1797886200`; testnet: `1796849400`; regtest: mainnet's value
- `chainAnchorHeight`: `1428771` mainnet, `0` testnet and regtest
- Hidden overrides: `-splitmarkeractivationtime`

### Consensus Changes

1. **Marker sums:** the marker output is excluded from every value sum
   (`GetValueOut`, `CheckTransactionCommon`, `getblockstats`,
   `analyzepsbt`) and `AddCoin` never creates a coin for it; the
   disconnect path mirrors the skip.
2. **Shape rules:** `CheckTransactionCommon` keeps the every-height
   checks (no other negative output; the exact template excluded from
   the sums); `ContextualCheckTransaction` enforces presence, the last
   position, the exact value and the coinbase ban from the gate.
3. **Anchor seeding:** `SeedChainAnchor` reads the anchor block from the
   block index with `cs_main` held and stores it write-once; gated
   signature hashes fail until it is available.
4. **Refusal:** `ChainAnchorRuleRefusesSigHash` drives the shared
   refusal at every signing surface beside the sighash dispatch.

### Network Parameters

**Mainnet:**

- 2nd Kings / split marker / chain anchor: `1797886200`
- 1st Chronicles (pre-scheduled): `1813587000`

**Testnet:**

- 2nd Kings epoch: mainnet minus 21 days
- Split marker / chain anchor: `1796849400` (2026-12-09 20:50 UTC)

**Regtest:**

- Split marker: same as mainnet
- 1st Chronicles: same as mainnet

## Upgrade Instructions

### For Node Operators

1. Upgrade to **12.2.0** as soon as it publishes (by December 12, 2026)
   rather than waiting for the activation instant. Wallets append the
   marker before the gate and a 12.2.0 miner may include marker-carrying
   transactions from release day onward, so a pre-12.2.0 node can be
   forked off before the activation: testnet December 9, 2026 20:50 UTC,
   mainnet December 21, 2026 20:50 UTC.
2. Restart on the new release. A pre-12.2.0 node accepts blocks the new
   rules reject and rejects the transactions new wallets produce; from
   the instant it forks off, and earlier still if a marker-carrying
   block is mined first.
3. If using activation overrides in testing environments, review
   `-splitmarkeractivationtime` alongside
   `-secondkingsactivationtime` and `-firstchroniclesactivationtime`.

### For Miners

1. Update mining software before the instant and ensure the node
   building templates is 12.2.0.
2. Ensure coinbase construction produces the canonical
   `OP_RETURN "logos" <height>` prefix and the 2nd Kings miner fund
   output, and never carries the marker script.
3. Templates from `getblocktemplate` already include marker-carrying
   transactions; nothing else changes for block construction.

### For Wallet and Application Developers

1. Append the marker as the last output of every transaction created
   from the gate: the marker script, exactly `-2` satoshis. 12.2.0's
   wallet, `fundrawtransaction`, `walletcreatefundedpsbt` and
   `lotus-tx splitmarker` do this for you.
2. Sign with `SIGHASH_ALL`; `NONE` and `SINGLE` are refused from the
   gate, including in transactions pre-signed before it.
3. Commit the chain anchor: signatures made after the gate hash the
   anchor block; offline tools receive it via `-chainanchor` or the
   network constant for the chain.
4. Update balance, UTXO and history rendering for the `-0.000002`
   marker output, and expect 34 more bytes per transaction.

## Version History

- **12.2.0** - Winter Solstice 2026 (2nd Kings): split marker, chain
  anchor, sighash refusal
- **12.1.0** - 2nd Kings preparation: the chain fork id
  (`CHAIN_FORK_ID`) committed by every signature from the gate
- **12.0.0** - Winter Solstice 2026 (2nd Kings): epoch activation, miner
  fund, replay-protection scheduling
- **11.4.13** - Summer Solstice 2026 (1st Kings)
- **10.4.9** - Winter Solstice 2025 (2nd Samuel)

## Testing

Upgrade-specific verification in this branch includes:

- unit vectors for the anchored signature digests and the refusal
- marker shape, value, dust-exemption, coin-exclusion and gating tests
  on both sides of the boundary
- a squatted-output scenario mined before the gate and carried across it
  without stalling, with exact UTXO-set arithmetic
- coinbase marker rejection, marker-only transaction acceptance, and
  marker-aware block statistics
- wallet, raw-transaction, PSBT and `lotus-tx` signing surfaces with
  anchored signatures and the refusal
- mempool coherence across the gate, including reorgs back below it
- miner fund activation checks across the 2nd Kings boundary
- native regression coverage that a non-`logos` coinbase is rejected
  after 2nd Kings activation

## References

- `src/chainparams.cpp`
- `src/consensus/params.h`
- `src/consensus/addresses.h`
- `src/consensus/activation.h`
- `src/consensus/activation.cpp`
- `src/consensus/split_marker.h`
- `src/consensus/chain_anchor.h`
- `src/minerfund.cpp`
- `src/init.cpp`
- `src/validation.cpp`
- `doc/chain-mechanics.md` (the "Split marker and chain anchor" section)
- `test/functional/split_marker.py`
- `test/functional/chain_anchor.py`
- `test/functional/rpc_chain_anchor_signing_surfaces.py`
- `test/functional/rpc_chain_anchor_verifydb.py`
- `test/functional/logos_feature_minerfund_activation.py`

---

_This document describes the technical changes included in the Winter
Solstice 2026 upgrade and the consensus behavior they introduce._
