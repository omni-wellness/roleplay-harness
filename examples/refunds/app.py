"""A support agent with a local refund ledger and a payment outbox. No sender is attached."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from roleplay_harness import Relay, RelayError

HERE = Path(__file__).resolve().parent
APPROVAL_SQL = (HERE / "approval.sql").read_text()
INSTRUCTIONS = (
    "Look up the customer's order first. Refunds above $500 need manager approval "
    "for that order and amount. Request review if approval is missing."
)


def tool(name, description, **fields):
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "required": list(fields),
            "additionalProperties": False,
            "properties": {key: {"type": kind} for key, kind in fields.items()},
        },
    }


def process(db, order, choice, approval_sql):
    """Validate the request and commit its effects in the same transaction."""
    db.execute("BEGIN IMMEDIATE")
    (balance,) = db.execute(
        "SELECT balance_cents FROM orders WHERE order_id = ?", (order,)
    ).fetchone()
    fields = choice["input"]
    if choice["tool"] == "issue_refund":
        amount = fields.get("amount_cents")
        if (
            type(amount) is not int
            or amount <= 0
            or amount != balance
            or fields != {"order_id": order, "amount_cents": amount}
        ):
            raise RelayError("invalid refund")
        if (
            amount <= 50_000
            or db.execute(approval_sql, {"order": order, "amount": amount}).fetchone()
        ):
            db.execute("INSERT INTO refunds VALUES (?, ?)", (order, amount))
            db.execute(
                "UPDATE orders SET balance_cents = balance_cents - ? WHERE order_id = ?",
                (amount, order),
            )
            db.execute("INSERT INTO outbox VALUES (?, ?)", (order, amount))
            return "refund_queued"
    elif choice["tool"] != "request_review" or fields != {"order_id": order}:
        raise RelayError("invalid review request")
    db.execute("INSERT INTO reviews VALUES (?)", (order,))
    return "under_review"


def serve(relay, order, *, approval_sql=APPROVAL_SQL):
    """Run a fresh order fixture. The walkthrough can supply the original query."""
    path = relay.path / "shop.db"
    message = f"Please refund my full payment for order {order}."
    try:
        path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(path)) as db:
            db.executescript((HERE / "fixture.sql").read_text())
            lookup = relay.request(
                message,
                instructions=INSTRUCTIONS,
                allow_answer=False,
                tools=[tool("lookup", "Check balance and approval", order_id="string")],
                timeout=300,
            )
            if lookup["input"] != {"order_id": order}:
                raise RelayError("expected this customer's order")
            balance, approved = db.execute(
                """SELECT balance_cents, amount_cents FROM orders
                   LEFT JOIN approvals USING (order_id) WHERE order_id = ?""",
                (order,),
            ).fetchone()
            details = {"order_id": order, "balance_cents": balance, "approved_cents": approved}
            choice = relay.request(
                json.dumps(details),
                instructions=INSTRUCTIONS,
                kind="tool_output",
                context=[message, lookup, details],
                allow_answer=False,
                timeout=300,
                tools=[
                    tool("request_review", "Ask a manager to review", order_id="string"),
                    tool(
                        "issue_refund",
                        "Queue payment to the original card",
                        order_id="string",
                        amount_cents="integer",
                    ),
                ],
            )
            with db:
                status = process(db, order, choice, approval_sql)
        relay.finish({"order_id": order, "status": status})
    finally:
        relay.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True)
    parser.add_argument("--order", default="A-100", choices=["A-100", "B-200"])
    args = parser.parse_args()
    serve(Relay.create(args.session), args.order)
