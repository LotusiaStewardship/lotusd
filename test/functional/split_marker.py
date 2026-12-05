#!/usr/bin/env python3
# Copyright (c) 2026 The Lotusia Stewardship
# Distributed under the MIT software license, see the accompanying
# file COPYING or http://www.opensource.org/licenses/mit-license.php.
"""Test the split marker rules (ADR 004, rule 1).

Every non-coinbase transaction must end with one fixed output: the marker
script, value -2 satoshis. The shape rules (marker only as the last output,
with exactly that value, no other negative output) hold at every height, so
they are checked before and after the gate here. Only the marker's presence
is gated, and it is checked on both sides of the gate. The marker is
excluded from value sums and is never a coin.
"""

from decimal import Decimal

from test_framework.address import key_to_p2pkh, script_to_p2sh
from test_framework.key import ECKey
from test_framework.messages import (
    COIN,
    COutPoint,
    CTransaction,
    CTxIn,
    CTxOut,
    ToHex,
)
from test_framework.script import (
    OP_CHECKSIG,
    OP_DROP,
    OP_DUP,
    OP_EQUALVERIFY,
    OP_HASH160,
    OP_ROLL,
    CScript,
    CScriptOp,
    SIGHASH_ALL,
    SIGHASH_FORKID,
    SignatureHashForkId,
    hash160,
)
from test_framework.test_framework import BitcoinTestFramework
from test_framework.util import assert_equal, assert_raises_rpc_error

# The marker template from ADR 004.
MARKER_SCRIPT_HEX = "76a9143cef0aa1e78a891f8aa34e08831605e085fbc67488ac"
MARKER_SCRIPT = CScript(bytes.fromhex(MARKER_SCRIPT_HEX))
MARKER_VALUE = -2

# A P2PKH output script that is not the marker.
OTHER_P2PKH = CScript(
    bytes.fromhex("76a914" + "00" * 20 + "88ac"))

# The gate for this test, crossed explicitly with setmocktime below.
ACTIVATION_TIME = 2000000000
# Keep the chain fork id (ADR 003, another card) out of this test's scope.
REPLAY_PROTECTION_OFF_TIME = ACTIVATION_TIME + 1000000000

FEE = 1000

# consensus.h: the serialized-transaction size limit, 1,000,000 bytes (the
# BCH-style decimal megabyte). The size boundary tests below deliberately
# cross the 100 KB standardness line, so both nodes run with
# -acceptnonstdtxn to reach the consensus limit itself.
MAX_TX_SIZE = 1000000

# The fixed number of OP_DROPs in the size-boundary redeem script, bounding
# the scriptSig padding the hand-signed transactions may carry.
PAD_DROPS = 12


class SplitMarkerTest(BitcoinTestFramework):

    def set_test_params(self):
        self.num_nodes = 2
        self.setup_clean_chain = True
        self.extra_args = [[
            "-whitelist=noban@127.0.0.1",
            "-splitmarkeractivationtime={}".format(ACTIVATION_TIME),
            "-replayprotectionactivationtime={}".format(
                REPLAY_PROTECTION_OFF_TIME),
            "-acceptnonstdtxn",
        ], [
            "-whitelist=noban@127.0.0.1",
            "-splitmarkeractivationtime={}".format(ACTIVATION_TIME),
            "-replayprotectionactivationtime={}".format(
                REPLAY_PROTECTION_OFF_TIME),
            "-acceptnonstdtxn",
            "-blockfilterindex",
        ]]

    def skip_test_if_missing_module(self):
        self.skip_if_no_wallet()

    def build_and_sign(self, utxo, outputs):
        """Sign a raw transaction spending utxo to a list of CTxOut."""
        tx = CTransaction()
        tx.vin.append(
            CTxIn(COutPoint(int(utxo["txid"], 16), utxo["vout"]), b""))
        tx.vout.extend(outputs)
        signed = self.nodes[0].signrawtransactionwithwallet(ToHex(tx))
        assert signed["complete"]
        return signed["hex"]

    def assert_reject(self, hex_tx, reason):
        result = self.nodes[0].testmempoolaccept([hex_tx])
        assert_equal(len(result), 1)
        assert_equal(result[0]["allowed"], False)
        assert_equal(result[0]["reject-reason"], reason)

    def fund_p2sh_key(self, node, key):
        """Fund a P2SH output spendable by `key` through a redeem script
        that rolls each of the PAD_DROPS padding stack items to the top and
        OP_DROPs it (the pads sit below the signature pair, and OP_DROP
        consumes from the top), then runs P2PKH. Returns (txid, vout,
        amount, script_hex, redeem)."""
        pubkey = key.get_pubkey().get_bytes()
        roll_ops = []
        # The pads stack up below the signature pair: after the redeem
        # script is popped, the pad depths from the top are k+1, k, ..., 1.
        for depth in range(PAD_DROPS + 1, 1, -1):
            roll_ops += [CScriptOp.encode_op_n(depth), OP_ROLL, OP_DROP]
        redeem = CScript(roll_ops + [
            OP_DUP, OP_HASH160, hash160(pubkey), OP_EQUALVERIFY, OP_CHECKSIG])
        addr = script_to_p2sh(redeem)
        script_hex = node.getaddressinfo(addr)["scriptPubKey"]
        fund_txid = node.sendtoaddress(addr, 1000)
        block_hash = node.generatetoaddress(1, node.getnewaddress())[0]
        funded = node.getrawtransaction(fund_txid, True, block_hash)
        for out in funded["vout"]:
            if out["scriptPubKey"]["hex"] == script_hex:
                return fund_txid, out["n"], int(Decimal(str(
                    out["value"])) * COIN), script_hex, redeem
        raise AssertionError("funding output not found")

    def hand_signed_padded_tx(self, node, key, utxo, target_size,
                              with_marker):
        """A hand-signed raw transaction whose serialized size is exactly
        target_size bytes. The bulk of the padding comes from standard
        P2PKH outputs (34 bytes each); the byte-exact remainder is a
        series of zero-byte pushes in the scriptSig, which the P2SH redeem
        script OP_DROPs, so CLEANSTACK (mandatory here) still holds and
        the signature digest — which does not cover the scriptSig — signs
        the transaction regardless of the padding."""
        txid, vout, amount, script_hex, redeem = utxo
        # The padding outputs go to a throwaway script: they are never
        # spendable, so the wallet never coin-selects 29000 of them later.
        recipient_script = OTHER_P2PKH

        # A megabyte-class transaction needs a megabyte-class fee to clear
        # the min relay fee (1000 satoshis per kB): 3 satoshis per byte is
        # safely above it, and the 1000-satoshi floor covers small targets.
        fee = max(FEE, 3 * target_size)
        output_value = 1000
        assert amount - fee >= PAD_DROPS * output_value

        # The digest covers everything but the scriptSigs, so the signature
        # commits whatever outputs the transaction ends up with and each
        # attempt signs afresh. This chain enforces SIGHASH_FORKID at every
        # height (mandatory verify flags), so the digest is the forkid
        # serializer over the redeem script with the spent amount; replay
        # protection is off here, so no fork value rides the sighash type.
        sighash_type = SIGHASH_ALL | SIGHASH_FORKID
        pubkey = key.get_pubkey().get_bytes()

        # Count of padding outputs: leave scriptSig room for exactly
        # PAD_DROPS pushes of 520 bytes each, since the redeem script's drop
        # count is fixed (it is baked into the funding scriptPubKey) and
        # must consume precisely the padding pushes. Byte-level rounding can
        # push the pad out of that range, so neighboring output counts are
        # tried too.
        for attempt in range(5):
            output_count = (target_size - PAD_DROPS * 520 - 120) // 34 \
                + attempt
            tx = CTransaction()
            tx.vin.append(CTxIn(COutPoint(int(txid, 16), vout), b""))
            for _ in range(output_count):
                tx.vout.append(CTxOut(output_value, recipient_script))
            if with_marker:
                tx.vout.append(CTxOut(MARKER_VALUE, MARKER_SCRIPT))
            assert amount - fee >= output_count * output_value

            sighash = SignatureHashForkId(redeem, tx, 0, sighash_type, amount)
            sig = key.sign_ecdsa(sighash) + bytes([sighash_type])

            pad = target_size - len(tx.serialize())
            for _ in range(6):
                # Exactly PAD_DROPS pushes: one per redeem-script roll/drop.
                if not (PAD_DROPS * 520 - 519 < pad <= PAD_DROPS * 520):
                    break
                # Consensus caps script elements at 520 bytes, so the pad
                # is a series of full pushes rather than one.
                pushes = [b"\x00" * 520] * (pad // 520)
                if pad % 520:
                    pushes.append(b"\x00" * (pad % 520))
                # The redeem script goes last: P2SH consumes it from the top
                # of the stack, rolls each pad to the top and drops it, then
                # runs the P2PKH check.
                tx.vin[0].scriptSig = CScript(
                    pushes + [sig, pubkey, redeem])
                size = len(tx.serialize())
                if size == target_size:
                    return ToHex(tx), size, tx
                # Growing the pad past a push boundary also grows the push
                # prefix, so the first correction can overshoot; the retry
                # pulls the pad back within the same encoding and lands
                # exactly.
                pad += target_size - size
        raise AssertionError(
            "could not pad transaction to exact size (last {})".format(size))

    def tx_size_boundaries(self):
        """The consensus size limit accounts the marker's 34 bytes."""
        node = self.nodes[0]
        key = ECKey()
        key.generate()

        self.log.info("Pre-gate: fund the size-boundary key")
        utxo = self.fund_p2sh_key(node, key)
        twin_utxo = self.fund_p2sh_key(node, key)

        self.log.info(
            "Pre-gate: a raw transaction within 34 bytes of the consensus "
            "size limit mines")
        plain_hex, plain_size, _ = self.hand_signed_padded_tx(
            node, key, utxo, MAX_TX_SIZE - 30, with_marker=False)
        assert plain_size <= MAX_TX_SIZE
        assert_equal(
            node.testmempoolaccept([plain_hex])[0]["allowed"], True)
        plain_txid = node.sendrawtransaction(plain_hex)
        block_hash = node.generatetoaddress(1, node.getnewaddress())[0]
        assert plain_txid in node.getblock(block_hash)["tx"]

        self.log.info(
            "Pre-gate: the same transaction with the marker appended would "
            "be over the limit; a marker transaction at exactly the limit "
            "is valid and the block template assembles with it")
        # Over the limit: the plain twin plus the marker's 34 bytes.
        _, _, twin_tx = self.hand_signed_padded_tx(
            node, key, twin_utxo, MAX_TX_SIZE - 30, with_marker=False)
        twin_tx.vout.append(CTxOut(MARKER_VALUE, MARKER_SCRIPT))
        oversize_hex = ToHex(twin_tx)
        assert_equal(len(bytes.fromhex(oversize_hex)), MAX_TX_SIZE + 4)
        self.assert_reject(oversize_hex, "bad-txns-oversize")

        # Exactly the limit: a distinct transaction carrying the marker as
        # its last output, sized to MAX_TX_SIZE inclusive.
        exact_hex, exact_size, _ = self.hand_signed_padded_tx(
            node, key, twin_utxo, MAX_TX_SIZE, with_marker=True)
        assert_equal(exact_size, MAX_TX_SIZE)
        assert_equal(
            node.testmempoolaccept([exact_hex])[0]["allowed"], True)
        exact_txid = node.sendrawtransaction(exact_hex)
        block_hash = node.generatetoaddress(1, node.getnewaddress())[0]
        block = node.getblock(block_hash)
        assert exact_txid in block["tx"], \
            "the block template did not assemble the limit-sized marker tx"

        self.log.info(
            "Post-gate: the over-the-limit re-creation (with marker) is "
            "rejected with bad-txns-oversize")
        return oversize_hex

    def assert_oversize_postgate(self, node, oversize_hex):
        self.assert_reject(oversize_hex, "bad-txns-oversize")
        # The consensus limit is enforced on blocks too: the node refuses to
        # assemble a block containing the oversize transaction.
        assert_raises_rpc_error(-25, "bad-txns-oversize",
                                node.generateblock, node.getnewaddress(),
                                [oversize_hex])

    def run_test(self):
        node = self.nodes[0]
        addr = node.getnewaddress()

        # Mature coinbases to spend.
        node.generatetoaddress(110, addr)

        # The size boundaries mine their own funded blocks first, so the
        # wallet utxos captured below are untouched by them.
        oversize_hex = self.tx_size_boundaries()

        utxos = node.listunspent()
        assert len(utxos) >= 2
        funding = utxos[0]
        funding_amount = int(Decimal(funding["amount"]) * COIN)
        recipient_amount = funding_amount - FEE

        assert node.getblockchaininfo()["mediantime"] < ACTIVATION_TIME

        self.log.info("Before the gate, a transaction without the marker "
                      "is accepted")
        plain_hex = node.signrawtransactionwithwallet(
            node.createrawtransaction(
                [{"txid": funding["txid"], "vout": funding["vout"]}],
                {addr: funding["amount"] - Decimal(FEE) / COIN}))["hex"]
        assert_equal(
            node.testmempoolaccept([plain_hex])[0]["allowed"], True)

        self.log.info("At every height, the marker may only be the last "
                      "output with -2 satoshis, and it is value-neutral")
        marker_hex = self.build_and_sign(funding, [
            CTxOut(recipient_amount, bytes.fromhex(
                node.getaddressinfo(addr)["scriptPubKey"])),
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
        ])
        result = node.testmempoolaccept([marker_hex])[0]
        assert_equal(result["allowed"], True)
        # The marker is excluded from the output sum: the fee tallies as
        # inputs minus the recipient alone, with no contribution from -2.
        assert_equal(
            Decimal(result["fees"]["base"]), Decimal(FEE) / COIN)

        self.log.info("Before the gate, a misplaced marker is rejected")
        misplaced_hex = self.build_and_sign(utxos[1], [
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
            CTxOut(20000, OTHER_P2PKH),
        ])
        self.assert_reject(misplaced_hex, "bad-txns-split-marker")

        self.log.info("Cross the gate")
        for n in self.nodes:
            n.setmocktime(ACTIVATION_TIME)
        node.generatetoaddress(12, addr)
        assert node.getblockchaininfo()["mediantime"] >= ACTIVATION_TIME

        self.log.info("After the gate, a transaction without the marker "
                      "is rejected with bad-txns-split-marker-missing")
        assert_raises_rpc_error(-26, "bad-txns-split-marker-missing",
                                node.sendrawtransaction, plain_hex)
        self.assert_reject(plain_hex, "bad-txns-split-marker-missing")

        self.log.info("After the gate, the marker transaction is accepted, "
                      "mined, and never becomes a coin")
        # The chain-anchor rule (ADR 004, rule 2) activates at this gate too,
        # so re-sign: post-gate signatures commit the chain anchor and the
        # pre-gate signature no longer verifies. txid is
        # signature-independent, so this is the same transaction.
        marker_hex = self.build_and_sign(funding, [
            CTxOut(recipient_amount, bytes.fromhex(
                node.getaddressinfo(addr)["scriptPubKey"])),
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
        ])
        # The marker output carries -2 satoshis. It is excluded from the
        # value sums and is never a coin, so the UTXO-set total moves by the
        # coinbase outputs minus exactly the transaction fee (recipient value
        # plus fee) — never 2 satoshis more or less. If AddCoin ever let the
        # marker into the UTXO set, total_amount would differ by 2 satoshis.
        total_before = node.gettxoutsetinfo()["total_amount"]
        marker_txid = node.sendrawtransaction(marker_hex)
        assert_equal(
            node.testmempoolaccept([marker_hex])[0]["txid"], marker_txid)
        block_hash = node.generatetoaddress(1, addr)[0]
        block = node.getblock(block_hash)
        assert marker_txid in block["tx"]
        total_after = node.gettxoutsetinfo()["total_amount"]
        coinbase = node.getrawtransaction(block["tx"][0], True, block_hash)
        coinbase_sum = sum(Decimal(str(out["value"])) for out in
                           coinbase["vout"])
        assert_equal(total_after, total_before + coinbase_sum
                     - Decimal(FEE) / COIN)

        assert node.gettxout(marker_txid, 1) is None
        recipient_out = node.gettxout(marker_txid, 0)
        assert recipient_out is not None
        assert_equal(
            recipient_out["value"], Decimal(recipient_amount) / COIN)

        self.log.info("The verbose JSON renders the marker output's value "
                      "as exactly -2 satoshis")
        for rendered_vout in (
                node.getrawtransaction(marker_txid, True,
                                       block_hash)["vout"][-1],
                node.decoderawtransaction(marker_hex)["vout"][-1]):
            assert_equal(Decimal(str(rendered_vout["value"])),
                         Decimal("-0.000002"))
            assert_equal(Decimal(str(rendered_vout["value"])) * COIN, -2)
        # The marker is the only output a decoder ever reports negative.
        assert all(Decimal(str(out["value"])) >= 0
                   for out in node.decoderawtransaction(
                       marker_hex)["vout"][:-1])

        self.log.info("Post-gate: the over-the-limit marker transaction is "
                      "refused, on the mempool and at the block level")
        self.assert_oversize_postgate(node, oversize_hex)

        self.log.info("A blockfilterindex node still builds filters for "
                      "marker blocks")
        self.sync_all()
        assert_equal(self.nodes[1].getbestblockhash(),
                     node.getbestblockhash())
        filter_result = self.nodes[1].getblockfilter(block_hash, "basic")
        assert len(filter_result["filter"]) > 0

        self.log.info("The coinbase is exempt from the marker")
        coinbase = node.getrawtransaction(block["tx"][0], True, block_hash)
        assert all(vout["value"] >= 0 for vout in coinbase["vout"])

        self.log.info("After the gate, every other malformed marker shape "
                      "is still rejected")
        self.assert_reject(self.build_and_sign(utxos[1], [
            CTxOut(20000, OTHER_P2PKH),
            CTxOut(MARKER_VALUE, OTHER_P2PKH),
        ]), "bad-txns-vout-negative")

        self.assert_reject(self.build_and_sign(utxos[1], [
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
        ]), "bad-txns-split-marker")

        self.assert_reject(self.build_and_sign(utxos[1], [
            CTxOut(20000, OTHER_P2PKH),
            CTxOut(MARKER_VALUE - 1, MARKER_SCRIPT),
        ]), "bad-txns-split-marker")

        self.log.info("Wallet sends carry the marker, and the marker is "
                      "never listed as spendable")
        # Several wallet sends: each post-gate send appends the marker as the
        # last output.
        send_txids = [
            node.sendtoaddress(addr, 2),
            node.sendtoaddress(addr, 1),
            node.sendmany('', {addr: 1}),
        ]
        node.generatetoaddress(1, addr)
        for txid in send_txids:
            decoded = node.decoderawtransaction(
                node.gettransaction(txid)["hex"])
            marker_index = len(decoded["vout"]) - 1
            assert_equal(
                decoded["vout"][marker_index]["scriptPubKey"]["hex"],
                MARKER_SCRIPT_HEX)
            assert_equal(
                Decimal(decoded["vout"][marker_index]["value"]) * 1000000, -2)
            # The marker never becomes a coin, on no surface: gettxout has
            # nothing at its outpoint...
            assert node.gettxout(txid, marker_index) is None

        # ... listunspent never lists it ...
        for unspent in node.listunspent():
            assert unspent["scriptPubKey"] != MARKER_SCRIPT_HEX, \
                "listunspent listed the split marker"
            assert Decimal(unspent["amount"]) > 0

        # ... and a scan of the whole UTXO set for the marker script finds
        # nothing.
        scan = node.scantxoutset("start", ["raw({})".format(MARKER_SCRIPT_HEX)])
        assert_equal(scan["success"], True)
        assert_equal(scan["total_amount"], 0)
        assert_equal(scan["unspents"], [])

        # Sanity: the wallet is still fully spendable despite carrying
        # markers on every send.
        assert node.getbalance() > 0


if __name__ == '__main__':
    SplitMarkerTest().main()
