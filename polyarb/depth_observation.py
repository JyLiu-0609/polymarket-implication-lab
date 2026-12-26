"""Receipt-level diagnostics. A delivered frame is evidence only for the legs it updates."""
from collections import Counter
from dataclasses import dataclass

from .util import utc


def timestamp(value):
    if value is not None:
        try:
            return utc(value)
        except (OSError, OverflowError, ValueError):
            pass
    return None


@dataclass
class LegReceipts:
    updates: int = 0
    exchange_advances: int = 0
    stale_on_receipt: int = 0
    last_exchange: float | None = None
    last_receipt: float | None = None
    connection: str | None = None

    def observe(self, stamp, arrived, connection, max_age):
        self.updates += 1
        if self.last_exchange is not None and self.connection == connection and stamp > self.last_exchange:
            self.exchange_advances += 1
        if arrived - stamp > max_age:
            self.stale_on_receipt += 1
        self.last_exchange, self.last_receipt, self.connection = stamp, arrived, connection

    def report(self):
        return dict(updates=self.updates, exchange_advances=self.exchange_advances,
                    stale_on_receipt=self.stale_on_receipt,
                    last_exchange_at=timestamp(self.last_exchange),
                    last_received_at=timestamp(self.last_receipt))


class DepthObservation:
    def __init__(self, tokens, max_age):
        self.legs = {token: LegReceipts() for token in tokens}
        self.max_age = max_age
        self.states = Counter()

    def observe(self, depth, ref):
        updated = False
        for token, leg in self.legs.items():
            if depth.refs.get(token) == ref:
                leg.observe(depth.last_exchange[token], depth.receipts[token], depth.connection, self.max_age)
                updated = True
        return updated

    def report(self):
        return dict(legs=[leg.report() for leg in self.legs.values()], states=dict(self.states))
