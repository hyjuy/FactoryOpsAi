"""fab_params.yaml이 docs/FAB_MODEL.md의 손계산과 맞는지 확인한다."""
import pytest

from params import availability, load_params, minutes_per_lot, route, visits, MIN_PER_DAY

P = load_params()


def test_route_is_15_steps_reentrant():
    r = route(P)
    assert len(r) == 15
    assert r[:5] == ["Clean", "Deposition", "Photo", "Etch", "Metrology"]
    assert all(visits(P, g) == 3 for g in P["groups"])


@pytest.mark.parametrize(
    "group, expected",
    [("Clean", 0.8921), ("Deposition", 0.8562), ("Photo", 0.8690), ("Etch", 0.8873), ("Metrology", 0.9649)],
)
def test_availability_matches_doc(group, expected):
    assert availability(P["groups"][group]) == pytest.approx(expected, abs=5e-5)


@pytest.mark.parametrize(
    "group, batch, expected",
    [("Clean", 4, 0.578), ("Clean", 3, 0.771), ("Deposition", None, 0.803),
     ("Photo", None, 0.857), ("Etch", None, 0.775), ("Metrology", None, 0.475)],
)
def test_hand_calc_utilization_matches_doc(group, batch, expected):
    g = P["groups"][group]
    load = P["release"]["lots_per_day"] * visits(P, group) * minutes_per_lot(g, batch)
    cap = g["tools"] * MIN_PER_DAY * availability(g)
    assert load / cap == pytest.approx(expected, abs=5e-4)
