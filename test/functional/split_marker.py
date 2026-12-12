#!/usr/bin/env python3
# Copyright (c) 2026 The Lotusia Stewardship
# Distributed under the MIT software license, see the accompanying
# file COPYING or http://www.opensource.org/licenses/mit-license.php.
"""Test the split marker rules (ADR 004, rule 1).

Every non-coinbase transaction must end with one fixed output: the marker
script, value -2 satoshis. The marker is excluded from value sums and is
never a coin. Only the marker's presence and its shape are gated: below the
gate a transaction may carry the marker template in any position with any
value and it is just an ordinary output (the anti-stall scenario below),
while from the gate the marker script may appear only as the last output
with exactly that value, and the coinbase may not carry the script at all.
The every-height rules (no other negative output, the template excluded
from the sums) are checked before and after the gate here.
"""

from decimal import Decimal

from test_framework.address import key_to_p2pkh, script_to_p2sh
from test_framework.blocktools import (
    create_block,
    create_coinbase,
    prepare_block,
)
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

    # CCoinsViewCache-sized constants matching src/rpc/blockchain.cpp's
    # PER_UTXO_OVERHEAD: sizeof(COutPoint) + sizeof(uint32_t) + sizeof(bool).
    PER_UTXO_OVERHEAD = 36 + 4 + 1

    def squatted_marker_pre_gate_no_stall(self):
        """A squatted marker output — the marker script with a positive
        value at a non-last position — is an ordinary coin. Mine one below
        the gate, cross the gate, and connect past it: the chain must not
        stall, the squatted coin must stay in the UTXO set with its exact
        value in every sum, and a spend attempt must reach the signature
        rather than a missing coin. A skip that matched the marker script
        alone would vanish the squatted coin from GetValueOut, AddCoin and
        the UTXO-set arithmetic, and this scenario would fail at the fee,
        the coin lookup and the UTXO-set delta."""
        node = self.nodes[0]
        change_addr = node.getnewaddress()
        change_script = bytes.fromhex(
            node.getaddressinfo(change_addr)["scriptPubKey"])
        squat_value = 5000

        # Fund a dedicated coin so the squatted transaction's arithmetic
        # is exact.
        fund_addr = node.getnewaddress()
        fund_txid = node.sendtoaddress(fund_addr, 1)
        fund_block = node.generatetoaddress(1, change_addr)[0]
        fund_script = node.getaddressinfo(fund_addr)["scriptPubKey"]
        funded = node.getrawtransaction(fund_txid, True, fund_block)
        utxo = next(out for out in funded["vout"]
                    if out["scriptPubKey"]["hex"] == fund_script)
        amount = int(Decimal(str(utxo["value"])) * COIN)

        squat_tx = CTransaction()
        squat_tx.vin.append(
            CTxIn(COutPoint(int(fund_txid, 16), utxo["n"]), b""))
        squat_tx.vout.extend([
            CTxOut(squat_value, MARKER_SCRIPT),
            CTxOut(amount - squat_value - FEE, change_script),
        ])
        signed = node.signrawtransactionwithwallet(ToHex(squat_tx))
        assert signed["complete"]
        result = node.testmempoolaccept([signed["hex"]])[0]
        assert_equal(result["allowed"], True)
        # GetValueOut sums the squatted output: the fee is exactly FEE. A
        # script-only skip would report FEE + squat_value here.
        assert_equal(Decimal(result["fees"]["base"]), Decimal(FEE) / COIN)
        squat_txid = node.sendrawtransaction(signed["hex"])
        block_hash = node.generatetoaddress(1, change_addr)[0]
        assert squat_txid in node.getblock(block_hash)["tx"]
        # AddCoin added it: the squatted output sits at its outpoint with
        # its exact value. A script-only skip would leave gettxout empty.
        squat_out = node.gettxout(squat_txid, 0)
        assert squat_out is not None
        assert_equal(Decimal(str(squat_out["value"])) * COIN, squat_value)

        total_before = node.gettxoutsetinfo()["total_amount"]

        # Cross the gate; the chain connects past the squatted coin.
        for n in self.nodes:
            n.setmocktime(ACTIVATION_TIME)
        cross_hashes = node.generatetoaddress(12, change_addr)
        assert node.getblockchaininfo()["mediantime"] >= ACTIVATION_TIME

        coinbase_total = Decimal(0)
        for cross_hash in cross_hashes:
            coinbase = node.getrawtransaction(
                node.getblock(cross_hash)["tx"][0], True, cross_hash)
            coinbase_total += sum(
                Decimal(str(out["value"])) for out in coinbase["vout"])
        total_after = node.gettxoutsetinfo()["total_amount"]
        # The UTXO set moved by the coinbases alone: the squatted value is
        # still in the set, unmoved by 2 satoshis in either direction.
        assert_equal(total_after, total_before + coinbase_total)

        # The squatted coin is still there post-gate.
        assert node.gettxout(squat_txid, 0) is not None

        # A spend of the squatted coin reaches script execution and fails
        # on the unknown key (the marker payload is a hash of a chain
        # string, not of any pubkey): the coin is present and its value
        # summed exactly, so the refusal is never a missing input. The
        # scriptSig pads the attempt past the minimum transaction size and
        # shapes it like a real signature attempt.
        spend = CTransaction()
        spend.vin.append(CTxIn(
            COutPoint(int(squat_txid, 16), 0),
            CScript([b"\x00" * 64, b"\x00" * 71, b"\x00" * 33])))
        spend.vout.append(CTxOut(MARKER_VALUE, MARKER_SCRIPT))
        result = node.testmempoolaccept([ToHex(spend)])[0]
        assert_equal(result["allowed"], False)
        assert "missingorspent" not in result["reject-reason"], \
            result["reject-reason"]
        assert "mandatory-script-verify-flag-failed" in \
            result["reject-reason"], result["reject-reason"]

        # Balance arithmetic: the spendable balance is exactly the listed
        # unspent coins — neither the unsolvable squatted coin nor any
        # marker output leaks into it.
        assert_equal(
            node.getbalance(),
            sum(unspent["amount"] for unspent in node.listunspent()))
        assert node.getbalance() > 0

        return squat_txid, squat_value

    def coinbase_marker_forbidden(self):
        """From the gate the coinbase may not carry the marker script
        anywhere, in any position and with any value: submit a hand-built
        block whose coinbase ends with the compliant marker output and read
        the shape refusal."""
        node = self.nodes[0]
        best_hash = node.getbestblockhash()
        block_time = node.getblockheader(best_hash)["time"]
        height = node.getblockcount() + 1
        coinbase = create_coinbase(height)
        coinbase.vout.append(CTxOut(MARKER_VALUE, MARKER_SCRIPT))
        coinbase.rehash()
        block = create_block(int(best_hash, 16), coinbase, height,
                             block_time + 1)
        prepare_block(block)
        assert_equal(node.submitblock(ToHex(block)), "bad-txns-split-marker")

    def marker_only_tx_accepted(self):
        """A transaction whose only output is the marker (value sum zero)
        is accepted and mined from the gate."""
        node = self.nodes[0]
        fund_addr = node.getnewaddress()
        fund_txid = node.sendtoaddress(fund_addr, Decimal("0.001"))
        fund_block = node.generatetoaddress(1, node.getnewaddress())[0]
        fund_script = node.getaddressinfo(fund_addr)["scriptPubKey"]
        funded = node.getrawtransaction(fund_txid, True, fund_block)
        utxo = next(out for out in funded["vout"]
                    if out["scriptPubKey"]["hex"] == fund_script)
        amount = int(Decimal(str(utxo["value"])) * COIN)

        marker_only = self.build_and_sign(
            {"txid": fund_txid, "vout": utxo["n"]},
            [CTxOut(MARKER_VALUE, MARKER_SCRIPT)])
        result = node.testmempoolaccept([marker_only])[0]
        assert_equal(result["allowed"], True)
        # The marker output is excluded from the value sum, so the whole
        # input is the fee.
        assert_equal(Decimal(result["fees"]["base"]), Decimal(amount) / COIN)
        txid = node.sendrawtransaction(marker_only)
        block_hash = node.generatetoaddress(1, node.getnewaddress())[0]
        assert txid in node.getblock(block_hash)["tx"]
        # The marker never becomes a coin.
        assert node.gettxout(txid, 0) is None

    def getblockstats_marker_aware(self):
        """A post-gate block's statistics equal the marker-excluded values:
        total_out, the fee stats and utxo_size_inc never see the -2
        output."""
        node = self.nodes[0]
        fund_addr = node.getnewaddress()
        fund_txid = node.sendtoaddress(fund_addr, Decimal("0.01"))
        fund_block = node.generatetoaddress(1, node.getnewaddress())[0]
        fund_script = node.getaddressinfo(fund_addr)["scriptPubKey"]
        funded = node.getrawtransaction(fund_txid, True, fund_block)
        utxo = next(out for out in funded["vout"]
                    if out["scriptPubKey"]["hex"] == fund_script)
        in_amount = int(Decimal(str(utxo["value"])) * COIN)
        out_amount = in_amount - FEE

        spend_tx = CTransaction()
        spend_tx.vin.append(
            CTxIn(COutPoint(int(fund_txid, 16), utxo["n"]), b""))
        spend_tx.vout.extend([
            CTxOut(out_amount, bytes.fromhex(fund_script)),
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
        ])
        spend_hex = node.signrawtransactionwithwallet(
            ToHex(spend_tx))["hex"]
        txid = node.sendrawtransaction(spend_hex)
        block_hash = node.generateblock(
            node.getnewaddress(), [spend_hex])["hash"]
        assert txid in node.getblock(block_hash)["tx"]

        stats = node.getblockstats(block_hash)
        coinbase = node.getrawtransaction(
            node.getblock(block_hash)["tx"][0], True, block_hash)
        tx_size = len(bytes.fromhex(spend_hex))

        def out_size(script_hex):
            return (8 + 1 + len(script_hex) // 2
                    + self.PER_UTXO_OVERHEAD)

        # The spend replaces a coin of the same script (the funding output)
        # with a recipient output of that same script; the marker output —
        # also 34 serialized bytes — must contribute nothing.
        expected_utxo_inc = sum(
            out_size(out["scriptPubKey"]["hex"]) for out in coinbase["vout"])

        # Amount fields render as XPI decimals; counts and sizes stay ints.
        def xpi(sats):
            return Decimal(sats) / COIN

        assert_equal(stats["total_out"], xpi(out_amount))
        assert_equal(stats["totalfee"], xpi(FEE))
        assert_equal(stats["avgfee"], xpi(FEE))
        assert_equal(stats["minfee"], xpi(FEE))
        assert_equal(stats["maxfee"], xpi(FEE))
        assert_equal(stats["medianfee"], xpi(FEE))
        assert_equal(stats["ins"], 1)
        # The raw output count includes the marker, but the value sums and
        # the UTXO-set size delta do not.
        assert_equal(stats["outs"], len(coinbase["vout"]) + 2)
        assert_equal(stats["utxo_size_inc"], expected_utxo_inc)
        assert_equal(stats["txs"], 2)
        assert_equal(stats["total_size"], tx_size)
        assert_equal(stats["avgtxsize"], tx_size)
        assert_equal(stats["mintxsize"], tx_size)
        assert_equal(stats["maxtxsize"], tx_size)
        assert_equal(stats["mediantxsize"], tx_size)
        assert_equal(stats["avgfeerate"], xpi(FEE // tx_size))
        assert_equal(stats["minfeerate"], xpi(FEE // tx_size))
        assert_equal(stats["maxfeerate"], xpi(FEE // tx_size))
        assert_equal(stats["medianfeerate"], xpi(FEE // tx_size))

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

        self.log.info("Before the gate, the shape rules are not active: a "
                      "misplaced marker is accepted as an ordinary output")
        addr_script = bytes.fromhex(
            node.getaddressinfo(addr)["scriptPubKey"])
        misplaced_amount = int(Decimal(utxos[1]["amount"]) * COIN)
        misplaced_hex = self.build_and_sign(utxos[1], [
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
            CTxOut(20000, OTHER_P2PKH),
            CTxOut(misplaced_amount - 20000 - FEE, addr_script),
        ])
        result = node.testmempoolaccept([misplaced_hex])[0]
        assert_equal(result["allowed"], True)
        # The template output is excluded from the value sum below the gate
        # too: the fee tallies as the inputs minus the ordinary outputs
        # alone, with no contribution from -2.
        assert_equal(
            Decimal(result["fees"]["base"]), Decimal(FEE) / COIN)

        self.log.info("Cross the gate, carrying a squatted marker output "
                      "across it without stalling")
        squatted_txid, squatted_value = self.squatted_marker_pre_gate_no_stall()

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

        # A marker-script output with a wrong negative value is not the
        # marker: the every-height negative check names it.
        self.assert_reject(self.build_and_sign(utxos[1], [
            CTxOut(20000, OTHER_P2PKH),
            CTxOut(MARKER_VALUE - 1, MARKER_SCRIPT),
        ]), "bad-txns-vout-negative")

        # A squatted output (marker script, positive value, misplaced) is
        # rejected from the gate by the shape rule even with a compliant
        # marker closing the transaction.
        squatted_amount = int(Decimal(utxos[1]["amount"]) * COIN)
        self.assert_reject(self.build_and_sign(utxos[1], [
            CTxOut(20000, MARKER_SCRIPT),
            CTxOut(squatted_amount - 20000 - FEE, addr_script),
            CTxOut(MARKER_VALUE, MARKER_SCRIPT),
        ]), "bad-txns-split-marker")

        self.log.info("The coinbase never carries the marker script")
        self.coinbase_marker_forbidden()

        self.log.info("A transaction with only the marker output is "
                      "accepted and mined")
        self.marker_only_tx_accepted()

        self.log.info("Block statistics equal the marker-excluded values")
        self.getblockstats_marker_aware()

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
        # only the squatted pre-gate coin — the scan is by script alone,
        # and a marker-script output with a positive value is an ordinary
        # coin by design. The marker template itself (the script with -2)
        # never became a coin: its outpoints appear nowhere here.
        scan = node.scantxoutset("start", ["raw({})".format(MARKER_SCRIPT_HEX)])
        assert_equal(scan["success"], True)
        assert_equal(scan["total_amount"],
                     Decimal(squatted_value) / COIN)
        assert_equal(len(scan["unspents"]), 1)
        assert_equal(scan["unspents"][0]["txid"], squatted_txid)
        assert_equal(Decimal(str(scan["unspents"][0]["amount"])) * COIN,
                     squatted_value)

        # Sanity: the wallet is still fully spendable despite carrying
        # markers on every send.
        assert node.getbalance() > 0


if __name__ == '__main__':
    SplitMarkerTest().main()
