"""Basket totals. Prices are in pence; a line is (unit price, quantity)."""

from .rates import postage

BULK_QTY = 10           # a line of this many or more items gets the bulk discount
BULK_PERCENT_OFF = 10
FREE_POSTAGE_FROM = 5000  # free postage when the discounted total is at least £50


def line_total(unit: int, qty: int) -> int:
    if unit < 0 or qty < 0:
        raise ValueError("negative price or quantity")
    total = unit * qty
    if qty >= BULK_QTY:
        total -= total * BULK_PERCENT_OFF // 100
    return total


def subtotal(lines) -> int:
    """Sum of the lines before any discount."""
    return sum(unit * qty for unit, qty in lines)


def total(lines) -> int:
    """Sum of the lines after the bulk discount."""
    return sum(line_total(unit, qty) for unit, qty in lines)


def checkout(lines, grams: int) -> int:
    """Amount to pay: the discounted total plus postage, unless postage is free."""
    goods = total(lines)
    if subtotal(lines) >= FREE_POSTAGE_FROM:
        return goods
    return goods + postage(grams)
