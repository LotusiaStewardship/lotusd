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
    OP_DUP,
    OP_EQUALVERIFY,
    OP_HASH160,
    CScript,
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


class SplitMarkerTest(BitcoinTestFramework):

    def set_test_params(self):
        self.num_nodes = 2
        self.setup_clean_chain = True
        self.extra_args = [[
            "-whitelist=noban@127.0.0.1",
            "-splitmarkeractivationtime={}".format(ACTIVATION_TIME),
            "-replayprotectionactivationtime={}".format(
                REPLAY_PROTECTION_OFF_TIME),
        ], [
            "-whitelist=noban@127.0.0.1",
            "-splitmarkeractivationtime={}".format(ACTIVATION_TIME),
            "-replayprotectionactivationtime={}".format(
                REPLAY_PROTECTION_OFF_TIME),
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

    def run_test(self):
        node = self.nodes[0]
        addr = node.getnewaddress()

        # Mature coinbases to spend.
        node.generatetoaddress(110, addr)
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
            CTxOut(MARKER_VALUE + 1, MARKER_SCRIPT),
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
