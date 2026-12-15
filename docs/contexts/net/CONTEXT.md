# net context contract

## Responsibility

Move blocks and transactions between peers and feed the node with what arrives, and serve node
state to out-of-process consumers over ZMQ and NNG. This context owns transport and relay, never
validation.

## Owns

`src/net.cpp`, `src/net.h`, `src/net_processing/` (relay policy, headers and block sync),
`src/netaddress.*`, `src/seeder/` (the DNS seeder), `src/zmq/` (pub/sub notifications), and
`src/nng_interface/` (the flatbuffers interface in `nng_interface.fbs` for indexers, pools, and
mining templates).

## Invariants

- Everything received from the wire is validated and stored by `consensus`; `net` never accepts or
  rejects on its own authority.
- Mainnet speaks P2P on port 10605 and RPC on 10604 (`nDefaultPort` in `src/chainparams.cpp`,
  `CBaseChainParams` in `src/chainparamsbase.cpp`); testnet uses 11605/11604 and regtest
  12605/12604.
- ZMQ and NNG are read paths for consumers; they cannot mutate chainstate or mempool.

## Contracts

Provides to `consensus`: blocks and transactions to validate. Provides to `rpc`: peer and network
state to report. Requires from `consensus`: validity verdicts before anything is stored or
relayed.

## Open questions

None. Interface changes to `nng_interface.fbs` are breaking for out-of-process consumers and need
versioning discussion before they land.
