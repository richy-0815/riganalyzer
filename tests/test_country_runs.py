"""Laenderwechsel entlang der Route (#116): Land je Tankstopp fuer den Diesel-Namen im Tankplan."""
import rig


def test_runs_follow_route_order():
    seq = [("DE", 0), ("DE", 0.5), ("AT", 1.0), ("AT", 1.5), ("DE", 2.0), ("IT", 2.5)]
    assert rig.country_runs(seq) == [{"cc": "DE", "km": 0}, {"cc": "AT", "km": 1.0}, {"cc": "DE", "km": 2.0}, {"cc": "IT", "km": 2.5}]


def test_single_sample_on_the_border_is_ignored():
    seq = [("FR", 0), ("FR", 0.5), ("CH", 1.0), ("FR", 1.5), ("FR", 2.0)]
    assert rig.country_runs(seq) == [{"cc": "FR", "km": 0}]


def test_empty_and_rounding():
    assert rig.country_runs([]) == []
    assert rig.country_runs([("ES", 12.345)]) == [{"cc": "ES", "km": 12.3}]
