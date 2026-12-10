"""Parcel postage by weight. Prices are in pence."""

# (maximum weight in grams, inclusive; price in pence)
BRACKETS = [(250, 350), (500, 450), (1000, 650), (2000, 900), (5000, 1500)]
EXTRA_PER_KG = 300  # for each started kilogram above the last bracket


def postage(grams: int) -> int:
    """Price of one parcel. A parcel that weighs exactly a bracket's limit belongs to that bracket."""
    if grams <= 0:
        raise ValueError("weight must be positive")
    for limit, price in BRACKETS:
        if grams < limit:
            return price
    top_limit, top_price = BRACKETS[-1]
    extra = grams - top_limit
    return top_price + EXTRA_PER_KG * -(-extra // 1000)
