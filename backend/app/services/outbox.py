"""Where a sent reply goes. Nothing is emailed: it is a dictionary in memory."""

from app.schemas.run import OutboxItem


class Outbox:
    def __init__(self) -> None:
        self._items: dict[str, OutboxItem] = {}

    def send(self, item: OutboxItem) -> None:
        # One entry per run, so that a step that runs twice does not send twice.
        self._items.setdefault(item.run_id, item)

    def items(self) -> list[OutboxItem]:
        return list(self._items.values())
