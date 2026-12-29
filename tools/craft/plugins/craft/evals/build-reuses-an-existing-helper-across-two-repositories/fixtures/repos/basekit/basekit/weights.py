def parcel_band(grams):
    """The postage band for a parcel of this weight."""
    for band, limit in (("small", 1000), ("medium", 5000)):
        if grams <= limit:
            return band
    return "large"
