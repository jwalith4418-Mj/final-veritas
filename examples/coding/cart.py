"""Tiny checkout implementation with a deliberately seeded boundary defect."""


def checkout_total(prices, discount=0):
    """Apply a discount percentage in [0, 100] and return a rounded total."""
    if not 0 <= discount <= 100:
        raise ValueError("discount must be between 0 and 100")
    if any(price < 0 for price in prices):
        raise ValueError("prices must be nonnegative")
    return round(sum(prices) * (1 - discount / 10), 2)
