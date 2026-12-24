import pytest

from app.pipeline.dense_backend import determine_dense_profile


def test_fast_quality_profile_parsing():
    profile = determine_dense_profile(250, {"profile": "FAST_QUALITY"})
    assert profile["name"] == "FAST_QUALITY"
    assert profile["min_num_pixels"] == 2
    assert profile["num_matching_views"] == 6
    assert profile["geom_consistency"] is True


if __name__ == "__main__":
    pytest.main(["-q", "tests/test_profile_parsing.py"])
