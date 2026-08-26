from dataclasses import dataclass


@dataclass(frozen=True)
class MarketBias:
    """
    Represents the directional market bias derived from
    the current macroeconomic environment.
    """

    asset: str
    bias: str
    confidence: str
    primary_driver: str
    secondary_driver: str
    interpretation: str
