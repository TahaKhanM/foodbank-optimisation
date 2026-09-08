import json
import subprocess
import sys
from itertools import product
from math import sumprod
from pathlib import Path

import pandas as pd
import pulp
import pytest

from foodbank import build_model, solve_parcel, validate_catalogue

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
POLICY = json.loads((EXAMPLES / "synthetic-policy.json").read_text())


@pytest.fixture
def foods():
    return pd.read_csv(EXAMPLES / "synthetic-foods.csv")


def test_demo_against_every_stock_combination(foods):
    # Evaluate the five-item fixture directly, independently of the PuLP constraints.
    data = foods.to_dict("list")
    pence = [round(price * 100) for price in data["Price (£)"]]
    feasible = []
    for counts in product(*(range(stock + 1) for stock in data["Stock"])):
        item_energy = [q * data["Calories (kcal)"][i] for i, q in enumerate(counts)]
        energy = sum(item_energy)
        if not 1800 <= energy <= 2200 or 2 * max(item_energy) > energy:
            continue
        if sumprod(counts, data["Protein (g)"]) < 70 or sumprod(counts, data["Fibre (g)"]) < 30:
            continue
        if sumprod(counts, data["Salt (g)"]) > 6 or sumprod(counts, data["Portions"]) < 5:
            continue
        if not 15 * energy <= 900 * sumprod(counts, data["Fat (g)"]) <= 35 * energy:
            continue
        categories = {data["Category"][i] for i, q in enumerate(counts) if q}
        if len(categories) >= 3:
            feasible.append((sumprod(counts, pence), counts))

    cost, best = min(feasible)
    result = json.loads(subprocess.check_output([sys.executable, ROOT / "foodbank.py"]))
    assert len(feasible) == 713
    assert sum(price == cost for price, _ in feasible) == 1
    assert result["totals"]["Price (£)"] == cost / 100 == 5.90
    assert result["quantities"] == {data["Item"][i]: q for i, q in enumerate(best) if q}


def test_exclusions_change_the_optimum_or_make_it_infeasible(foods):
    result = solve_parcel(foods, POLICY, exclude=[" pulse b "])
    assert result["totals"]["Price (£)"] == 7.20
    assert "Pulse B" not in result["quantities"]
    assert solve_parcel(foods, POLICY, exclude=["Protein E"]) == {
        "status": "Infeasible",
        "quantities": None,
        "totals": None,
    }


def test_calorie_cap_preserves_cheapest_mix(foods):
    # The original formulation with CBC 2.10.3 reported £3.44 for this case.
    frame = foods.iloc[:3].copy()
    frame["Stock"] = [3, 1, 3]
    frame["Price (£)"] = [0.32, 0.43, 1.56]
    frame["Calories (kcal)"] = [150, 40, 190]
    policy = {"nutrients": {"Calories (kcal)": [450, 650]}, "max_item_calorie_fraction": 0.75}
    result = solve_parcel(frame, policy)
    assert result["quantities"] == {"Grain A": 2, "Vegetable C": 1}
    assert result["totals"]["Price (£)"] == 2.20


def test_shares_require_energy_and_categories_ignore_case(foods):
    frame = foods.iloc[:2].copy()
    frame["Item"] = ["a-b", "a b"]
    frame["Category"] = ["grain", " Grain "]
    frame["Calories (kcal)"] = 0
    assert solve_parcel(frame, {})["quantities"] == {"a b": 1}
    assert solve_parcel(frame, {"min_categories": 2})["status"] == "Infeasible"
    assert solve_parcel(frame, {"max_item_calorie_fraction": 1})["status"] == "Infeasible"


def test_stopped_solver_does_not_claim_optimality(foods):
    class Interrupted(pulp.LpSolver):
        def actualSolve(self, problem):
            problem.assignStatus(pulp.LpStatusOptimal, pulp.LpSolutionIntegerFeasible)
            return problem.status

    result = solve_parcel(foods, POLICY, solver=Interrupted())
    assert result["status"] == "Not Solved"
    assert result["quantities"] is result["totals"] is None


@pytest.mark.parametrize(
    "column, value",
    [
        ("Item", " Grain A "),
        ("Price (£)", 0.015),
        ("Salt (g)", float("nan")),
        ("Stock", 0.5),
        ("Portions", True),
    ],
)
def test_reject_invalid_catalogue(foods, column, value):
    invalid = foods.astype({column: object})
    invalid.at[1, column] = value
    with pytest.raises(ValueError):
        validate_catalogue(invalid)


def test_invalid_policy_and_misspelled_exclusion(foods):
    for policy in [
        {"min_categories": True},
        {"stock": 2},
        {"max_item_calorie_fraction": 2},
        {"nutrients": {"Calories (kcal)": [2, 1]}},
    ]:
        with pytest.raises(ValueError):
            build_model(foods, policy)
    with pytest.raises(ValueError, match="unknown exclusions"):
        build_model(foods, {}, exclude=["typo"])
