// Copyright (c) 2026 The Lotusia Stewardship
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#ifndef BITCOIN_CONSENSUS_CHAIN_ANCHOR_H
#define BITCOIN_CONSENSUS_CHAIN_ANCHOR_H

#include <atomic>
#include <cstdint>

#include <uint256.h>

/**
 * The chain anchor (ADR 004, rule 2): the block hash of the validating
 * chain's block at the anchor height (params.chainAnchorHeight), appended to
 * every signature preimage while the rules are active.
 *
 * The anchor is a runtime value, never a compiled constant: it is read from
 * this chain's block index (with cs_main held) at startup and whenever the
 * active tip first covers the anchor height, so verbatim adoption of this
 * code on another chain commits that chain's own block. A node that has not
 * yet observed the anchor block simply reports no anchor, and every gated
 * signature hash fails until it is available.
 *
 * Rules 2 (anchor) and 3 (the SIGHASH_NONE / SIGHASH_SINGLE refusal) ride the
 * split-marker activation (IsSplitMarkerEnabled), not the ADR 003
 * replay-protection gate: on testnet the 2nd Kings gate has already passed,
 * so gating these rules on it would fork the chain ahead of the announced
 * activation. On mainnet the two instants coincide.
 *
 * This module is read-mostly state consumed from script threads without
 * cs_main, so it is stored in atomics and written only by validation while
 * seeding (see SeedChainAnchor in validation.h/cpp). The values are
 * write-once in practice: the anchor block at a fixed height cannot change.
 */

/** The seeded anchor block hash, or a null uint256 when not yet observed. */
uint256 GetChainAnchorBlockHash();

/** Whether the anchor rules are active at the last observed chain tip. */
bool IsChainAnchorRuleActive();

/** Store the anchor block hash (cs_main held; called from validation). */
void SetChainAnchorBlockHash(const uint256 &anchor);

/** Store whether the anchor rules are active at the current tip. */
void SetChainAnchorRuleActive(bool active);

#endif // BITCOIN_CONSENSUS_CHAIN_ANCHOR_H
