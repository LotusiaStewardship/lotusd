# wallet context contract

## Responsibility

Hold keys, build and sign transactions, and keep balances current against validated blocks. The
wallet is an optional component of the node and never participates in consensus decisions.

## Owns

`src/wallet/`: key management (`scriptpubkeyman.*`), coin selection (`coinselection.*`), fees
(`fees.*`), encryption (`crypter.*`), persistence on Berkeley DB (`bdb.*`) and SQLite
(`sqlite.*`, `db.*`), and the wallet RPC surface (`rpcwallet.*`, `rpcdump.*`).

## Invariants

- Wallet state changes only in response to blocks `consensus` has accepted, or to its own RPC
  commands.
- Keys and script templates follow the `lotus` address encoding from `src/addresses/`.
- Signing uses the fork-id-aware verify flags; `STANDARD_SCRIPT_VERIFY_FLAGS` is not the wallet
  signing context.

## Contracts

Provides to `rpc` and `qt`: wallet operations behind the `src/interfaces/` boundary. Requires
from `consensus`: validated blocks, mempool state, and fee estimates.

## Open questions

None. Wallet build failures on Boost 1.92 are a documented build-system matter
(README build section), not a wallet contract change.
