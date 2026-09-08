"""Find the cheapest nonempty parcel of whole packages under a supplied policy."""

import argparse
import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd
import pulp
from cbcbox import cbc_bin_path

PRICE = "Price (£)"
CALORIES = "Calories (kcal)"
KCAL_PER_GRAM = {
    "Fat (g)": 9,
    "Saturates (g)": 9,
    "Carbohydrate (g)": 4,
    "Sugars (g)": 4,
    "Protein (g)": 4,
}
NUTRIENTS = [CALORIES, *KCAL_PER_GRAM, "Fibre (g)", "Salt (g)"]
POLICY_FIELDS = {
    "nutrients",
    "energy_fractions",
    "max_item_calorie_fraction",
    "min_categories",
    "min_portions",
}


def package_price(value) -> Decimal:
    try:
        price = Decimal(str(value))
        if price.is_finite() and price > 0 and price == price.quantize(Decimal("0.01")):
            return price
    except InvalidOperation:
        pass
    raise ValueError(f"expected a positive price in whole pennies, got {value!r}")


def validate_catalogue(frame: pd.DataFrame) -> pd.DataFrame:
    if not frame.columns.is_unique:
        raise ValueError("catalogue has duplicate columns")
    missing = {"Item", PRICE, *NUTRIENTS} - set(frame.columns)
    if missing:
        raise ValueError(f"missing catalogue columns: {sorted(missing)}")
    if frame.empty:
        raise ValueError("catalogue must contain at least one item")

    frame = frame.reset_index(drop=True)
    names = frame["Item"].astype("string").fillna("").str.strip()
    if names.eq("").any() or names.str.casefold().duplicated().any():
        raise ValueError("item names must be nonempty and unique (ignoring case)")
    frame["Item"] = names
    frame[PRICE] = frame[PRICE].map(package_price)
    for column in [*NUTRIENTS, *frame.columns.intersection(["Stock", "Portions"])]:
        values = pd.to_numeric(frame[column].astype("string"), errors="coerce")
        if values.isna().any() or not all(0 <= n < math.inf for n in values):
            raise ValueError(f"{column}: expected finite nonnegative numbers")
        frame[column] = values
    if "Stock" in frame and (frame["Stock"] % 1 != 0).any():
        raise ValueError("stock must be whole units")
    if "Category" in frame:
        frame["Category"] = frame["Category"].astype("string").fillna("").str.strip().str.casefold()
    return frame


def number(value, label: str, *, fraction=False):
    if type(value) not in (int, float) or not 0 <= value < math.inf or (fraction and value > 1):
        raise ValueError(f"{label}: invalid bound {value!r}")
    return value


def constrain(problem, total, pair, label, calories=None):
    if not isinstance(pair, list) or len(pair) != 2:
        raise ValueError(f"{label}: expected [minimum, maximum], with null for an open bound")
    for bound in pair:
        if bound is not None:
            number(bound, label, fraction=calories is not None)
    lower, upper = pair
    if lower is not None and upper is not None and lower > upper:
        raise ValueError(f"{label}: minimum exceeds maximum")
    scale = 1 if calories is None else calories
    if lower is not None:
        problem += total >= lower * scale, f"{label}_min"
    if upper is not None:
        problem += total <= upper * scale, f"{label}_max"


def build_model(frame: pd.DataFrame, policy: dict, exclude=()):
    """Return the PuLP model (objective in pence), package variables and catalogue."""
    frame = validate_catalogue(frame)
    if not isinstance(policy, dict) or not all(
        isinstance(policy.get(key, {}), dict) for key in ("nutrients", "energy_fractions")
    ):
        raise ValueError("policy and nutrient bounds must be JSON objects")
    if unknown := policy.keys() - POLICY_FIELDS:
        raise ValueError(f"unknown policy fields: {sorted(unknown)}")

    names = frame["Item"].str.casefold()
    excluded = {name.strip().casefold() for name in exclude}
    if missing := excluded - set(names):
        raise ValueError(f"unknown exclusions: {sorted(missing)}")
    problem = pulp.LpProblem("food_parcel", pulp.LpMinimize)
    counts = []
    for i, name in enumerate(names):
        stock = int(frame.at[i, "Stock"]) if "Stock" in frame else None
        limit = 0 if name in excluded else stock
        counts.append(problem.add_variable(f"item_{i}", 0, limit, cat=pulp.LpInteger))
    problem += pulp.lpDot([int(p * 100) for p in frame[PRICE]], counts), "cost_pence"

    shares = policy.get("energy_fractions", {})
    has_cap = "max_item_calorie_fraction" in policy
    # A share has no denominator unless at least one selected package provides energy.
    eligible = counts
    if shares or has_cap:
        eligible = [counts[i] for i, energy in enumerate(frame[CALORIES]) if energy > 0]
    problem += pulp.lpSum(eligible) >= 1, "nonempty"

    # One shared total keeps the per-item cap matrix linear in the catalogue size.
    calories = problem.add_variable("calories", lowBound=0)
    problem += calories == pulp.lpDot(frame[CALORIES], counts), "total_calories"
    for nutrient, pair in policy.get("nutrients", {}).items():
        if nutrient not in NUTRIENTS:
            raise ValueError(f"unknown nutrient: {nutrient}")
        total = calories if nutrient == CALORIES else pulp.lpDot(frame[nutrient], counts)
        constrain(problem, total, pair, nutrient.split()[0])
    for nutrient, pair in shares.items():
        if nutrient not in KCAL_PER_GRAM:
            raise ValueError(f"no energy conversion for {nutrient}")
        energy = KCAL_PER_GRAM[nutrient] * pulp.lpDot(frame[nutrient], counts)
        constrain(problem, energy, pair, f"{nutrient.split()[0]}_share", calories)
    if has_cap:
        cap = number(
            policy["max_item_calorie_fraction"], "max_item_calorie_fraction", fraction=True
        )
        if cap == 0:
            raise ValueError("max_item_calorie_fraction must be positive")
        for i, energy in enumerate(frame[CALORIES]):
            problem += energy * counts[i] <= cap * calories, f"concentration_{i}"

    if "min_categories" in policy:
        minimum = policy["min_categories"]
        if type(minimum) is not int or minimum < 0 or "Category" not in frame:
            raise ValueError("min_categories requires a nonnegative integer and a Category column")
        represented = []
        for category, indices in frame.groupby("Category").groups.items():
            if not category:
                continue
            # A category can count towards the minimum only if it contains a chosen item.
            used = problem.add_variable(f"category_{len(represented)}", cat=pulp.LpBinary)
            problem += used <= pulp.lpSum(counts[i] for i in indices)
            represented.append(used)
        problem += pulp.lpSum(represented) >= minimum, "category_count"

    if "min_portions" in policy:
        if "Portions" not in frame:
            raise ValueError("min_portions requires a Portions column")
        minimum = number(policy["min_portions"], "min_portions")
        problem += pulp.lpDot(frame["Portions"], counts) >= minimum, "portions"
    return problem, counts, frame


def solve_parcel(frame: pd.DataFrame, policy: dict, exclude=(), solver=None) -> dict:
    problem, counts, frame = build_model(frame, policy, exclude)
    if solver is None:
        solver = pulp.COIN_CMD(path=cbc_bin_path(), msg=False)
    problem.solve(solver)

    # CBC can report an incumbent as Optimal when a time limit interrupted the search.
    status = pulp.LpStatus[problem.status]
    if status == "Optimal" and problem.sol_status != pulp.LpSolutionOptimal:
        status = "Not Solved"
    if status != "Optimal":
        return {"status": status, "quantities": None, "totals": None}

    if any(x.value() is None or not math.isfinite(x.value()) for x in counts):
        raise RuntimeError("solver returned invalid package counts")
    problem.roundSolution()
    selected = {i: x.value() for i, x in enumerate(counts) if x.value()}
    totals = {
        key: math.fsum(float(frame.at[i, key]) * q for i, q in selected.items())
        for key in NUTRIENTS
    }
    # The solver prints a rounded continuous total. Verify the parcel using the actual counts.
    problem.variablesDict()["calories"].varValue = totals[CALORIES]
    if not problem.valid(1e-6):
        raise RuntimeError("solver solution failed constraint validation")
    quantities = {frame.at[i, "Item"]: int(q) for i, q in selected.items()}
    return {
        "status": "Optimal",
        "quantities": quantities,
        "totals": {PRICE: pulp.value(problem.objective) / 100, **totals},
    }


def read_catalogue(path: Path) -> pd.DataFrame:
    reader = {".csv": pd.read_csv, ".xlsx": pd.read_excel}.get(path.suffix.lower())
    if reader is None:
        raise ValueError("catalogue must be a CSV or XLSX file")
    # Keep literal item codes like 'NA' and reject duplicate headers before pandas renames them.
    rows = reader(path, header=None, dtype=object, keep_default_na=False)
    if rows.empty:
        raise ValueError("empty catalogue")
    return rows.iloc[1:].set_axis(rows.iloc[0], axis="columns")


def unique_keys(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate policy key")
    return fields


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    examples = Path(__file__).parent / "examples"
    parser.add_argument("--catalogue", type=Path, default=examples / "synthetic-foods.csv")
    parser.add_argument("--policy", type=Path, default=examples / "synthetic-policy.json")
    parser.add_argument(
        "--exclude", action="append", default=[], help="exact item name, repeatable"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        frame = read_catalogue(args.catalogue)
        policy = json.loads(args.policy.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        result = solve_parcel(frame, policy, args.exclude)
        output = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(output, encoding="utf-8")
    except (ValueError, OSError, OverflowError, BadZipFile, pulp.PulpError, RuntimeError) as error:
        parser.exit(2, f"error: {error}\n")
    print(output, end="")
    return 0 if result["status"] == "Optimal" else 1


if __name__ == "__main__":
    raise SystemExit(main())
