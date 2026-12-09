"""Scaffold smoke test: package skeleton imports cleanly."""

import lecture_helper
from lecture_helper import api, domain


def test_package_skeleton_imports() -> None:
    assert lecture_helper.__version__ == "0.0.0"
    assert domain.__name__ == "lecture_helper.domain"
    assert api.__name__ == "lecture_helper.api"
