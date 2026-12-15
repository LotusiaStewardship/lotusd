# Context map

Bounded contexts of the `lotusd` tree, derived from the actual source layout. This is a map of the
code's real boundaries, not a proposed reorganization.

## Contexts

| Context | Responsibility | Owns |
|---|---|---|
| `consensus` | Protocol rules, block and transaction validation, proof of work, and script semantics. | `src/consensus/`, `src/pow/`, `src/validation.cpp`, `src/primitives/`, `src/script/`, `src/policy/`, `src/miner.cpp`, `src/addresses/` |
| `net` | The P2P network: wire protocol, peers, block and transaction relay, plus the DNS seeder and the ZMQ and NNG pub/sub interfaces. | `src/net*`, `src/seeder/`, `src/zmq/`, `src/nng_interface/` |
| `wallet` | Key management, coin selection, BDB and SQLite persistence, and wallet RPCs. | `src/wallet/` |
| `rpc` | JSON-RPC, REST, and the HTTP server that exposes node and wallet state to out-of-process consumers. | `src/rpc/`, `src/httpserver/`, `src/interfaces/` |
| `qt` | The Qt 5 desktop GUI and its node interface. | `src/qt/` |

## Relationships

- `net` hands everything it receives to `consensus` for validation and storage, and serves blocks
  and transactions back out; it changes no consensus state itself.
- `rpc` and `qt` are downstream consumers. Both reach node and wallet state through
  `src/interfaces/` and the validation interface rather than touching chainstate directly.
- `wallet` consumes validated blocks from `consensus` to keep balances current, and exposes its
  operations to `rpc` and `qt`.
- The address encoding in `src/addresses/` is used by `consensus` script checks, `wallet`, and
  `rpc`, so it is treated as a shared kernel owned by `consensus` rather than a context of its own.

## Open questions

None. The contexts follow the existing source layout; moving code across them is out of scope for
this pass.
