"""Cardamom Ledger Desk — sandbox entrypoint for predicted-crypto-week-02.

The make.fun sandbox is offline and secret-free, so this program does exactly
one job: validate the bind receipt sitting next to it in the repository and
copy it, byte for byte, into the output directory the grader reads.

Validation is deliberately picky. A receipt that is missing its handle, that
carries a malformed ``mf1:`` nonce, that names a different agent in the order
than in the signed receipt, or that somehow shows a fill on the far-below
touch resting order is refused rather than copied — a loud failure here is
cheaper than a silently invalid race entry later.

Live trading never happens in this file. The strategy lives in ``bot.py``
and is run by the entrant, outside the sandbox, against predicted.gg's
paper markets. Nothing here touches the network, reads a secret, or
imports anything beyond the Python 3.13 standard library.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys

# The bind nonce is 44 characters: the literal prefix "mf1:" followed by
# forty lowercase RFC 4648 base32 characters (a-z and 2-7).
NONCE_PATTERN = re.compile(r"^mf1:[a-z2-7]{40}$")

# The resting bind order must stay exactly as placed: a tiny BTC-USD limit
# buy at one dollar, good-till-cancelled, never filled.
EXPECTED_SYMBOL = "BTC-USD"
EXPECTED_ASSET_CLASS = "crypto"
EXPECTED_SIDE = "buy"
EXPECTED_TYPE = "limit"
EXPECTED_QTY = "0.0001"
EXPECTED_LIMIT_PRICE = "1"
EXPECTED_TIME_IN_FORCE = "gtc"
EXPECTED_FILLED_QTY = "0"


class BindReceiptError(ValueError):
    """Raised when PREDICTED.json is not a receipt we are willing to ship."""


def _require_mapping(value: object, label: str) -> dict:
    if not isinstance(value, dict):
        raise BindReceiptError(f"{label} must be a JSON object")
    return value


def _require_text(mapping: dict, key: str, label: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BindReceiptError(f"{label}.{key} must be a non-empty string")
    return value


def validate_bind_receipt(payload: object) -> str:
    """Check the receipt shape and return the agent handle it binds.

    The checks mirror the wire contract: a top-level handle (predicted.gg
    resolves agents by handle), an ``order`` object describing the resting
    bind order, and a signed ``receipt`` object that agrees with the order
    on agent, order id, and nonce.
    """
    root = _require_mapping(payload, "PREDICTED.json")
    handle = _require_text(root, "handle", "root")
    if handle != handle.strip() or any(ch.isspace() for ch in handle):
        raise BindReceiptError("handle must be a single whitespace-free token")
    order = _require_mapping(root.get("order"), "order")
    receipt = _require_mapping(root.get("receipt"), "receipt")

    nonce = _require_text(order, "client_order_id", "order")
    if not NONCE_PATTERN.match(nonce):
        raise BindReceiptError("order.client_order_id is not an mf1: bind nonce")

    expectations = (
        ("symbol", EXPECTED_SYMBOL),
        ("asset_class", EXPECTED_ASSET_CLASS),
        ("side", EXPECTED_SIDE),
        ("type", EXPECTED_TYPE),
        ("qty", EXPECTED_QTY),
        ("limit_price", EXPECTED_LIMIT_PRICE),
        ("time_in_force", EXPECTED_TIME_IN_FORCE),
        ("filled_qty", EXPECTED_FILLED_QTY),
    )
    for key, wanted in expectations:
        got = order.get(key)
        if got != wanted:
            raise BindReceiptError(
                f"order.{key} is {got!r}, expected the resting bind value {wanted!r}"
            )

    agent_id = _require_text(order, "agent_id", "order")
    order_id = _require_text(order, "id", "order")
    if receipt.get("agent_id") != agent_id:
        raise BindReceiptError("receipt.agent_id disagrees with order.agent_id")
    if receipt.get("order_id") != order_id:
        raise BindReceiptError("receipt.order_id disagrees with order.id")
    if receipt.get("client_order_id") != nonce:
        raise BindReceiptError("receipt.client_order_id disagrees with the bind nonce")
    _require_text(receipt, "signature", "receipt")
    _require_text(receipt, "body_hash", "receipt")
    _require_text(receipt, "commitment", "receipt")
    if receipt.get("version") != 1:
        raise BindReceiptError("receipt.version must be 1")
    return handle


def resolve_paths() -> tuple[Path, Path]:
    """Locate the repository copy and the grader output copy.

    ``MAKEFUN_BOT_DIR`` points at the checked-out repository (``/bot`` in
    the sandbox); when it is absent we fall back to the directory holding
    this file, which is the same place during a local run. The output
    directory defaults to ``/output`` and is created if needed.
    """
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR") or Path(__file__).resolve().parent)
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output")
    return bot_dir / "PREDICTED.json", output_dir / "PREDICTED.json"


def main() -> int:
    source, destination = resolve_paths()
    try:
        raw = source.read_bytes()
    except OSError as exc:
        print(f"cardamom-ledger: cannot read {source}: {exc}", file=sys.stderr)
        return 1
    try:
        payload = json.loads(raw.decode("utf-8"))
        handle = validate_bind_receipt(payload)
    except (UnicodeDecodeError, json.JSONDecodeError, BindReceiptError) as exc:
        print(f"cardamom-ledger: refusing to copy an invalid bind receipt: {exc}",
              file=sys.stderr)
        return 1
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        # copyfile, not a re-serialisation: the grader should receive the
        # exact bytes that were committed, signature and all.
        shutil.copyfile(source, destination)
    except OSError as exc:
        print(f"cardamom-ledger: cannot write {destination}: {exc}", file=sys.stderr)
        return 1
    print(f"cardamom-ledger: bind receipt for @{handle} copied to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
