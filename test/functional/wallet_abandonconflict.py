#!/usr/bin/env python3
# Copyright (c) 2014-2019 The Bitcoin Core developers
# Distributed under the MIT software license, see the accompanying
# file COPYING or http://www.opensource.org/licenses/mit-license.php.
"""Test the abandontransaction RPC.

 The abandontransaction RPC marks a transaction and all its in-wallet
 descendants as abandoned which allows their inputs to be respent. It can be
 used to replace "stuck" or evicted transactions. It only works on transactions
 which are not included in a block and are not currently in the mempool. It has
 no effect on transactions which are already abandoned.
"""
from decimal import Decimal

from test_framework.split_marker import append_split_marker
from test_framework.test_framework import BitcoinTestFramework
from test_framework.util import (
    assert_equal,
    assert_raises_rpc_error,
    satoshi_round,
)


class AbandonConflictTest(BitcoinTestFramework):
    def set_test_params(self):
        self.num_nodes = 2
        self.extra_args = [["-minrelaytxfee=0.001"], []]

    def skip_test_if_missing_module(self):
        self.skip_if_no_wallet()

    def run_test(self):
        def total_fees(*txids):
            total = 0
            for txid in txids:
                # '-=' is because gettransaction(txid)['fee'] returns a negative
                total -= self.nodes[0].gettransaction(txid)['fee']
            return satoshi_round(total)

        self.nodes[1].generate(100)
        self.sync_blocks()
        balance = self.nodes[0].getbalance()
        txA = self.nodes[0].sendtoaddress(
            self.nodes[0].getnewaddress(), Decimal('1000'))
        txB = self.nodes[0].sendtoaddress(
            self.nodes[0].getnewaddress(), Decimal('1000'))
        txC = self.nodes[0].sendtoaddress(
            self.nodes[0].getnewaddress(), Decimal('1000'))

        self.sync_mempools()
        self.nodes[1].generate(1)

        # Can not abandon non-wallet transaction
        assert_raises_rpc_error(-5, 'Invalid or non-wallet transaction id',
                                lambda: self.nodes[0].abandontransaction(txid='ff' * 32))
        # Can not abandon confirmed transaction
        assert_raises_rpc_error(-5, 'Transaction not eligible for abandonment',
                                lambda: self.nodes[0].abandontransaction(txid=txA))

        self.sync_blocks()
        newbalance = self.nodes[0].getbalance()

        # no more than fees lost
        assert balance - newbalance <= total_fees(txA, txB, txC)
        balance = newbalance

        # Disconnect nodes so node0's transactions don't get into node1's
        # mempool
        self.disconnect_nodes(0, 1)

        # Identify the 10btc outputs
        nA = next(tx_out["vout"] for tx_out in self.nodes[0].gettransaction(
            txA)["details"] if tx_out["amount"] == Decimal('1000'))
        nB = next(tx_out["vout"] for tx_out in self.nodes[0].gettransaction(
            txB)["details"] if tx_out["amount"] == Decimal('1000'))
        nC = next(tx_out["vout"] for tx_out in self.nodes[0].gettransaction(
            txC)["details"] if tx_out["amount"] == Decimal('1000'))

        inputs = []
        # spend 10btc outputs from txA and txB
        inputs.append({"txid": txA, "vout": nA})
        inputs.append({"txid": txB, "vout": nB})
        outputs = {}

        outputs[self.nodes[0].getnewaddress()] = Decimal('1499.998')
        outputs[self.nodes[1].getnewaddress()] = Decimal('500')
        # The split marker must close the transaction while the rules are
        # active; the template output is valid at every height, so the raw
        # flow appends it unconditionally (test_framework.split_marker).
        signed = self.nodes[0].signrawtransactionwithwallet(
            append_split_marker(self.nodes[0].createrawtransaction(inputs, outputs)))
        txAB1 = self.nodes[0].sendrawtransaction(signed["hex"])

        # Identify the 1499.9980 XPI output
        nAB = next(tx_out["vout"] for tx_out in self.nodes[0].gettransaction(
            txAB1)["details"] if tx_out["amount"] == Decimal('1499.998'))

        # Create a child tx spending AB1 and C
        inputs = []
        # Amount 1499.9980 XPI
        inputs.append({"txid": txAB1, "vout": nAB})
        # Amount 1000.0000 XPI
        inputs.append({"txid": txC, "vout": nC})
        outputs = {}
        outputs[self.nodes[0].getnewaddress()] = Decimal('2499.96')
        signed2 = self.nodes[0].signrawtransactionwithwallet(
            append_split_marker(self.nodes[0].createrawtransaction(inputs, outputs)))
        txABC2 = self.nodes[0].sendrawtransaction(signed2["hex"])

        # Create a child tx spending ABC2
        signed3_change = Decimal('2499.9')
        inputs = [{"txid": txABC2, "vout": 0}]
        outputs = {self.nodes[0].getnewaddress(): signed3_change}
        signed3 = self.nodes[0].signrawtransactionwithwallet(
            append_split_marker(self.nodes[0].createrawtransaction(inputs, outputs)))
        # note tx is never directly referenced, only abandoned as a child of
        # the above
        self.nodes[0].sendrawtransaction(signed3["hex"])

        # In mempool txs from self should increase balance from change
        newbalance = self.nodes[0].getbalance()
        assert_equal(newbalance, balance - Decimal('3000') + signed3_change)
        balance = newbalance

        # Restart the node so the parent tx is no longer in the mempool.
        # Two flags are needed together: -persistmempool=0, because
        # LoadMempool re-admits persisted transactions with bypass_limits,
        # which skips the minrelay check (validation.cpp), so a higher
        # -minrelaytxfee never evicts them from the reload; and
        # -minrelaytxfee=0.01, because the wallet re-submits its
        # unconfirmed transactions on wallet load (ResubmitWalletTransactions),
        # which would re-enter them into the fresh mempool at the default
        # relay rate.
        self.restart_node(0, extra_args=["-minrelaytxfee=0.01",
                                         "-persistmempool=0"])
        assert self.nodes[0].getmempoolinfo()['loaded']

        # Verify txs no longer in either node's mempool
        assert_equal(len(self.nodes[0].getrawmempool()), 0)
        assert_equal(len(self.nodes[1].getrawmempool()), 0)

        # Transactions which are not in the mempool should only reduce wallet balance.
        # Transaction inputs should still be spent, but the change not yet
        # received.
        newbalance = self.nodes[0].getbalance()
        assert_equal(newbalance, balance - signed3_change)
        # Unconfirmed received funds that are not in mempool also shouldn't show
        # up in unconfirmed balance.  Note that the transactions stored in the wallet
        # are not necessarily in the node's mempool.
        balances = self.nodes[0].getbalances()['mine']
        assert_equal(
            balances['untrusted_pending'] +
            balances['trusted'],
            newbalance)
        # Unconfirmed transactions which are not in the mempool should also
        # not be in listunspent
        assert txABC2 not in [utxo["txid"]
                              for utxo in self.nodes[0].listunspent(0)]
        balance = newbalance

        # Abandon original transaction and verify inputs are available again
        # including that the child tx was also abandoned
        self.nodes[0].abandontransaction(txAB1)
        newbalance = self.nodes[0].getbalance()
        assert_equal(newbalance, balance + Decimal('3000'))
        balance = newbalance

        # Keep the abandoned chain out of the mempool across another
        # restart, with the same two flags as above (the wallet would
        # otherwise re-submit the unconfirmed transactions on load).
        self.restart_node(0, extra_args=["-minrelaytxfee=0.01",
                                         "-persistmempool=0"])
        assert self.nodes[0].getmempoolinfo()['loaded']
        assert_equal(len(self.nodes[0].getrawmempool()), 0)
        assert_equal(self.nodes[0].getbalance(), balance)

        # If the transaction is re-sent the wallet also unabandons it. The
        # change should be available, and it's child transaction should remain
        # abandoned.
        # NOTE: Abandoned transactions are internal to the wallet, and tracked
        # separately from other indices.
        # This node relays at 10 sat/B and the raw send pays less, so boost
        # its effective fee with prioritisetransaction to get it accepted
        # (the tx's base fee is 2000 sat against a 4060 sat bar at this
        # rate; the boost is not persisted and touches no asserted value).
        self.nodes[0].prioritisetransaction(txid=txAB1, fee_delta=3000)
        self.nodes[0].sendrawtransaction(signed["hex"])
        newbalance = self.nodes[0].getbalance()
        assert_equal(newbalance, balance -
                     Decimal('2000') + Decimal('1499.998'))
        balance = newbalance

        # Send child tx again so it is no longer abandoned.
        self.nodes[0].sendrawtransaction(signed2["hex"])
        newbalance = self.nodes[0].getbalance()
        assert_equal(newbalance, balance - Decimal('1000')
                     - Decimal('1499.998') + Decimal('2499.96'))
        balance = newbalance

        # Restart with a relay fee above the re-sent transactions' rates
        # (and without persisting the mempool, as above): the wallet's
        # startup re-submission of them is refused, so they leave the
        # mempool view and the wallet stops counting their outputs.
        self.restart_node(0, extra_args=["-minrelaytxfee=0.2",
                                         "-persistmempool=0"])
        assert self.nodes[0].getmempoolinfo()['loaded']
        assert_equal(len(self.nodes[0].getrawmempool()), 0)
        newbalance = self.nodes[0].getbalance()
        assert_equal(newbalance, balance - Decimal('2499.96'))
        balance = newbalance

        # Create a double spend of AB1. Spend it again from only A's 10 output.
        # Mine double spend from node 1.
        inputs = []
        inputs.append({"txid": txA, "vout": nA})
        outputs = {}
        outputs[self.nodes[1].getnewaddress()] = Decimal('999.99')
        tx = self.nodes[0].createrawtransaction(inputs, outputs)
        signed = self.nodes[0].signrawtransactionwithwallet(append_split_marker(tx))
        self.nodes[1].sendrawtransaction(signed["hex"])
        self.nodes[1].generate(1)

        self.connect_nodes(0, 1)
        self.sync_blocks()

        # Verify that B and C's 1000.0000 XPI outputs are available for
        # spending again because AB1 is now conflicted
        newbalance = self.nodes[0].getbalance()
        assert_equal(newbalance, balance + Decimal('2000'))
        balance = newbalance

        # There is currently a minor bug around this and so this test doesn't
        # work.  See Issue #7315
        # Invalidate the block with the double spend and B's 1000.0000 XPI
        # output should no longer be available. Don't think C's should either
        self.nodes[0].invalidateblock(self.nodes[0].getbestblockhash())
        newbalance = self.nodes[0].getbalance()
        # assert_equal(newbalance, balance - Decimal('1000'))
        self.log.info(
            "If balance has not declined after invalidateblock then out of mempool wallet tx which is no longer")
        self.log.info(
            "conflicted has not resumed causing its inputs to be seen as spent.  See Issue #7315")
        self.log.info(str(balance) + " -> " + str(newbalance) + " ?")


if __name__ == '__main__':
    AbandonConflictTest().main()
