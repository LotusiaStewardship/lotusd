// Copyright (c) 2026 The Lotusia Stewardship
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#ifndef BITCOIN_CONSENSUS_SPLIT_MARKER_H
#define BITCOIN_CONSENSUS_SPLIT_MARKER_H

#include <amount.h>
#include <primitives/transaction.h>
#include <script/script.h>
#include <util/strencodings.h>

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
 */

/** The marker output value: -2 satoshis. */
static constexpr Amount SPLIT_MARKER_VALUE = -2 * SATOSHI;

/**
 * The marker scriptPubKey: OP_DUP OP_HASH160 <payload> OP_EQUALVERIFY
 * OP_CHECKSIG. The payload is HASH160 of the chain's split block marker
 * string (ADR 004).
 */
inline const CScript &SplitMarkerScript() {
    static const CScript marker =
        CScript() << OP_DUP << OP_HASH160
                  << ParseHex("3cef0aa1e78a891f8aa34e08831605e085fbc674")
                  << OP_EQUALVERIFY << OP_CHECKSIG;
    return marker;
}

inline bool IsSplitMarkerScript(const CScript &scriptPubKey) {
    return scriptPubKey == SplitMarkerScript();
}

inline bool IsSplitMarkerOutput(const CTxOut &txout) {
    return IsSplitMarkerScript(txout.scriptPubKey) &&
           txout.nValue == SPLIT_MARKER_VALUE;
}

#endif // BITCOIN_CONSENSUS_SPLIT_MARKER_H
