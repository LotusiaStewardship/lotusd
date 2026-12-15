# qt context contract

## Responsibility

Provide the desktop GUI: the node and wallet views, transaction display and signing, and the
Qt-based settings surface. The GUI is a consumer of the node; it implements no protocol behavior.

## Owns

`src/qt/`: the main window and views, the wallet GUI, the RPC console, and the Qt resource and
translation files.

## Invariants

- The GUI requires Qt 5 (>= 5.9.5); Qt 6 is not supported by this tree.
- All node and wallet access goes through `src/interfaces/`; the GUI never touches chainstate
  directly.
- The organization domain is `logos.cash` (`src/qt/guiconstants.h`); the binary is `lotus-qt`.

## Contracts

Provides to users: the desktop interface. Requires from `consensus`, `net`, and `wallet`: state
through the interfaces boundary, and from `rpc`: the same node interface for the console.

## Open questions

None. GUI work is build-adjacent on this host because system Qt 6 toolchains fail the tree; use
the documented Qt 5 toolchain.
