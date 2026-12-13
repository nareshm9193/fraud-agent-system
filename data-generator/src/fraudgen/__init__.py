"""fraudgen: seeded synthetic payment-fraud data with plug-in fraud patterns."""

from fraudgen.config import GeneratorConfig
from fraudgen.generator import Dataset, generate

__all__ = ["GeneratorConfig", "Dataset", "generate"]
__version__ = "0.2.0"
