from datetime import datetime
from app import qc


def test_valid_level():
    r = qc.check_level({"pressure": 100, "temperature": 20.0, "salinity": 35.5, "temperature_qc": "1", "salinity_qc": "1"}, 15)
    assert r["temperature_status"] == "valid" and 98 < r["depth"] < 100


def test_bad_flag_and_range_are_invalid_but_raw_value_kept():
    r = qc.check_level({"pressure": 50, "temperature": 99.99, "temperature_qc": "4", "salinity": 35.0}, 15)
    assert r["temperature_status"] == "invalid" and r["temperature"] == 99.99  # raw preserved
    assert "99.99" in r["qc_reason"]


def test_flag3_is_suspect_and_missing_is_missing():
    assert qc.check_level({"pressure": 10, "temperature": 25, "temperature_qc": "3", "salinity": 35}, 0)["temperature_status"] == "suspect"
    assert qc.check_level({"pressure": 10, "temperature": None, "salinity": 35}, 0)["temperature_status"] == "missing"


def test_profile_checks():
    ok = {"lat": 10, "lon": 60, "time": datetime(2024, 1, 1), "levels": [1]}
    assert qc.check_profile(ok)[0] == "valid"
    assert qc.check_profile({**ok, "lat": 95})[0] == "invalid"
    assert qc.check_profile({**ok, "time": None})[0] == "invalid"
    assert qc.check_profile({**ok, "levels": []})[0] == "invalid"
