"""PROJ-123: cancel an order in the proj-orders service."""


def cancel_order(order_id: str) -> None:
    """Mark the order cancelled and emit a domain event."""
    raise NotImplementedError(order_id)
