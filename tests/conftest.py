import json
from pathlib import Path

import pytest

from chief_of_staff.pipeline import Pipeline
from chief_of_staff.roles import load_roles

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def registry():
    return load_roles(ROOT / "roles")


@pytest.fixture
def pipe(registry, tmp_path):
    return Pipeline(registry, tmp_path / "data")


@pytest.fixture(scope="session")
def seed():
    return json.loads((ROOT / "tests/fixtures/seed_emails.json").read_text())
