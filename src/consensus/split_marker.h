// Copyright (c) 2026 The Lotusia Stewardship
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#ifndef BITCOIN_CONSENSUS_SPLIT_MARKER_H
#define BITCOIN_CONSENSUS_SPLIT_MARKER_H

#include <primitives/transaction.h>

/**
 * The split marker (ADR 004, rule 1).
 *
 * Every non-coinbase transaction ends with one fixed output carrying the
 * marker script and a value of -2 satoshis. The shape rules (the marker
 * script may appear only as the last output, with exactly this value, and no
 * other output may be negative) hold at every height, so signers can append
 * the marker without knowing the gate; only its presence is gated.
 *
 * The marker is excluded from value sums and is never a coin. The value is
 * -2 and not -1 because CTxOut::SetNull() uses -1.
 *
 * The shape definitions (the marker script, the value and the output
 * predicate) live with CTxOut in primitives/transaction.h; this header is
 * the consensus-side entry point for them.
 */

#endif // BITCOIN_CONSENSUS_SPLIT_MARKER_H
