MAX_DELAY = 30


def retry_delay(attempt):
    """Seconds to wait before retry number `attempt` (1-based): 1, 2, 4, ... doubling, capped at MAX_DELAY."""
    if attempt < 1:
        raise ValueError("attempt starts at 1")
    delay = 1
    for _ in range(attempt - 1):
        delay *= 2
        if delay >= MAX_DELAY:
            return MAX_DELAY
    return delay
