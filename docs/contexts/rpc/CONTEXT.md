# rpc context contract

## Responsibility

Expose node, chain, and wallet state to out-of-process consumers over JSON-RPC, REST, and the HTTP
server. This context is the API surface, not the logic behind it.

## Owns

`src/rpc/` (command handlers, JSON-RPC machinery), `src/httpserver/` (the HTTP layer),
`src/interfaces/` (the internal boundary the RPC and GUI use to reach node and wallet state), and
the per-command documentation in `doc/rpc/`.

## Invariants

- RPC authenticates with the cookie file in the data directory unless `-rpcuser`/`-rpcpassword`
  are set; the RPC port must not be exposed to the internet because it can spend wallet funds.
- Commands report state; they never alter consensus rules. Wallet-mutating commands go through the
  `wallet` context via `src/interfaces/`.
- `lotus-cli help` is the live command list; `doc/JSON-RPC-interface.md` documents the interface.

## Contracts

Provides to operators and external tooling: queries and wallet operations over JSON-RPC and REST.
Requires from `consensus`: chain and mempool state; from `wallet`: wallet state and operations.

## Open questions

None. Adding an RPC changes the public surface and ships with per-command docs in `doc/rpc/`.
