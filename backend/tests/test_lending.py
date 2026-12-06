import pytest

from src.domain import algorithm, desk, fixture, lending
from src.domain.contract import Parameters


def recipes_with_densities(densities):
    base = {channel: 40.0 for channel in desk.CHANNELS}
    return [{"code": code, "features": {**base, "viscosity_s": 40 + index},
            "density": density} for index, (code, density) in enumerate(densities)]


def pieces_with_densities(densities):
    return [{"code": code, "density": density} for code, density in densities]


def test_assignment_minimises_total_absolute_deviation():
    recipes = recipes_with_densities([("A", 1.30), ("B", 1.45), ("C", 1.60)])
    pieces = pieces_with_densities([("P1", 1.33), ("P2", 1.44), ("P3", 1.61)])
    result = lending.match(recipes, pieces)
    assert result["total_deviation"] == pytest.approx(0.05)
    assert {edge["piece"]: edge["recipe"] for edge in result["assignment"]} == \
        {"P1": "A", "P2": "B", "P3": "C"}


def test_only_forced_pairings_are_lendable():
    recipes = recipes_with_densities([("A", 1.30), ("B", 1.45), ("C", 1.60)])
    pieces = pieces_with_densities([("P1", 1.375), ("P2", 1.375), ("P3", 1.60)])
    result = lending.match(recipes, pieces)
    assert result["ambiguous"] == ["P1", "P2"]
    assert [edge["piece"] for edge in result["forced"]] == ["P3"]


def test_late_label_fixes_pair_and_rematches_rest():
    recipes = recipes_with_densities([("A", 1.30), ("B", 1.45), ("C", 1.60)])
    pieces = pieces_with_densities([("P1", 1.30), ("P2", 1.45), ("P3", 1.60)])
    result = lending.match(recipes, pieces, known=[("P3", "C")])
    assert [edge["piece"] for edge in result["fixed"]] == ["P3"]
    assert {edge["piece"]: edge["recipe"] for edge in result["assignment"]} == \
        {"P1": "A", "P2": "B", "P3": "C"}


def make_swap_tray():
    return desk.create(
        "tray",
        "run",
        recipes_with_densities([("A", 1.30), ("B", 1.45), ("C", 1.60), ("D", 1.75)]),
        pieces_with_densities([("1", 1.31), ("2", 1.46), ("3", 1.59), ("4", 1.76)]),
        "alice",
    )


def test_return_is_safe_to_repeat_and_excludes_lent_pieces():
    state = make_swap_tray()
    state, _ = desk.lend(state, ["1", "2"], "alice")
    assert desk.cabinet(state) == ["3", "4"]
    state, first = desk.return_piece(state, "1")
    assert first["already_in_cabinet"] is False
    state, second = desk.return_piece(state, "1")
    assert second["already_in_cabinet"] is True
    assert desk.cabinet(state) == ["1", "3", "4"]


def test_swap_waits_for_both_pieces_and_leaves_others_lent():
    state = make_swap_tray()
    state, _ = desk.lend(state, ["1", "2", "3", "4"], "alice")
    state, labeled = desk.label(state, "1", "B")
    swap = labeled["corrections"]["swaps"]
    assert [entry["pieces"] for entry in swap] == [["1", "2"]]
    assert labeled["corrections"]["unchanged"] == [
        {"piece": "3", "recipe": "C"}, {"piece": "4", "recipe": "D"}
    ]
    state, _ = desk.return_piece(state, "1")
    with pytest.raises(ValueError):
        desk.reissue(state, "1")
    state, _ = desk.return_piece(state, "2")
    state, first = desk.reissue(state, "1")
    assert first == {"piece": "1", "recipe": "B", "borrower": "alice"}
    state, second = desk.reissue(state, "2")
    assert second == {"piece": "2", "recipe": "A", "borrower": "alice"}
    assert {code: loan["recipe"] for code, loan in state["loans"].items()} == \
        {"1": "B", "2": "A", "3": "C", "4": "D"}


def test_reissue_requires_physical_return():
    state = make_swap_tray()
    state, _ = desk.lend(state, ["1"], "alice")
    with pytest.raises(ValueError):
        desk.reissue(state, "1")


def test_released_piece_counts_as_cabinet_only_after_return():
    state = make_swap_tray()
    state, _ = desk.lend(state, ["1"], "alice")
    state, _ = desk.return_piece(state, "1")
    assert "1" in desk.cabinet(state)
    state, _ = desk.lend(state, ["1"], "alice")
    assert "1" not in desk.cabinet(state)


def test_calibration_scores_new_recipes():
    rows = fixture.sample_rows()
    result = algorithm.evaluate(rows, Parameters())
    calibration = result["diagnostics"]["calibration"]
    features = {channel: rows[0][channel] for channel in desk.CHANNELS}
    scored = algorithm.scored_density(calibration, features)
    assert isinstance(scored, float)


def test_tray_requires_one_piece_per_recipe():
    with pytest.raises(ValueError):
        desk.create("t", "r", recipes_with_densities([("A", 1.3), ("B", 1.4)]),
                    pieces_with_densities([("1", 1.3)]))


def test_three_piece_swap_forms_one_group():
    state = desk.create(
        "t", "r",
        recipes_with_densities([("A", 1.30), ("B", 1.45), ("C", 1.60), ("D", 1.75)]),
        pieces_with_densities([("1", 1.31), ("2", 1.46), ("3", 1.59), ("4", 1.74)]),
        "alice",
    )
    state, _ = desk.lend(state, ["1", "2", "3", "4"], "alice")
    state, _ = desk.label(state, "1", "B")
    state, _ = desk.label(state, "2", "C")
    plan = desk.correction_plan(state)
    assert [swap["pieces"] for swap in plan["swaps"]] == [["1", "2", "3"]]
    assert plan["unchanged"] == [{"piece": "4", "recipe": "D"}]


def test_reissued_piece_leaves_cabinet_again():
    state = desk.create(
        "t", "r",
        recipes_with_densities([("A", 1.30), ("B", 1.45)]),
        pieces_with_densities([("1", 1.31), ("2", 1.46)]),
        "alice",
    )
    state, _ = desk.lend(state, ["1", "2"], "alice")
    state, _ = desk.return_piece(state, "1")
    state, _ = desk.reissue(state, "1", "alice")
    assert "1" not in desk.cabinet(state)
    # Returning again after re-issue is a new physical event.
    state, result = desk.return_piece(state, "1")
    assert result["already_in_cabinet"] is False
    assert "1" in desk.cabinet(state)


def test_forced_pairs_match_brute_force_optima():
    import itertools

    import numpy as np

    rng = np.random.default_rng(7)
    for _ in range(40):
        size = int(rng.integers(1, 5))
        recipes = [{"code": f"R{i}", "density": round(float(rng.uniform(1, 2)), 4)} for i in range(size)]
        pieces = [{"code": f"P{i}", "density": round(float(rng.uniform(1, 2)), 4)} for i in range(size)]
        result = lending.match(recipes, pieces)
        cost = np.abs(np.array([r["density"] for r in recipes])[:, None]
                      - np.array([p["density"] for p in pieces])[None, :])
        totals = [(float(cost[np.arange(size), perm].sum()), perm)
                  for perm in itertools.permutations(range(size))]
        best = min(total for total, _ in totals)
        optima = [(total, perm) for total, perm in totals
                  if abs(total - best) <= 1e-9 * max(1.0, best)]
        expected = {
            (index, recipe_index) for index, recipe_index in enumerate(optima[0][1])
            if all(choice[1][index] == recipe_index for choice in optima)
        }
        observed = {
            (next(i for i, r in enumerate(recipes) if r["code"] == edge["recipe"]),
             next(i for i, p in enumerate(pieces) if p["code"] == edge["piece"]))
            for edge in result["forced"]
        }
        assert observed == expected
