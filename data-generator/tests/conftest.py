from pathlib import Path

import pytest

from fraudgen import GeneratorConfig, generate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def tiny_cfg() -> GeneratorConfig:
    return GeneratorConfig.from_yaml(ROOT / "configs" / "tiny.yaml")


@pytest.fixture(scope="session")
def tiny(tiny_cfg):
    return generate(tiny_cfg)
