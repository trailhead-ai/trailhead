def round_half_up(x):
    return round(x)


def line_total(price, qty):
    return round_half_up(price * qty)
