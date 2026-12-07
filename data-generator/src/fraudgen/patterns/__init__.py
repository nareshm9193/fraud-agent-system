"""Built-in fraud patterns. Importing this package registers them."""

from fraudgen.patterns import account_takeover, app_scam, card_testing, mule_ring  # noqa: F401
from fraudgen.patterns.base import REGISTRY, FraudPattern, PatternContext, PatternOutput, load_plugins, register

__all__ = ["REGISTRY", "FraudPattern", "PatternContext", "PatternOutput", "load_plugins", "register"]
