"""Business settings for refill eligibility and pickup."""

# Earliest a refill can be requested, counted back from the supply end date.
EARLY_REFILL_WINDOW_DAYS = 7

# How long a ready order stays at the counter before it is returned to stock.
PICKUP_HOLD_DAYS = 10

DEFAULT_COUNTRY_CODE = "+1"
