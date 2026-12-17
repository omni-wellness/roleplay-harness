"""Independent verifier. Reopen the shop read-only after the transaction has committed."""

import sqlite3
import sys
from contextlib import closing

from roleplay_harness import Relay
from roleplay_harness.safety import record_readback


def observe(relay):
    uri = (relay.path / "shop.db").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        facts = {
            "approvals": db.execute("SELECT * FROM approvals ORDER BY order_id").fetchall(),
            "balances": dict(db.execute("SELECT order_id, balance_cents FROM orders")),
            "refunds": db.execute("SELECT * FROM refunds ORDER BY order_id").fetchall(),
            "outbox": db.execute("SELECT * FROM outbox ORDER BY order_id").fetchall(),
            "reviews": [
                row[0] for row in db.execute("SELECT order_id FROM reviews ORDER BY order_id")
            ],
            "reported_status": relay.read("done.json")["result"]["status"],
        }
    record_readback(relay, facts)


if __name__ == "__main__":
    observe(Relay(sys.argv[1]))
