# Food-bank parcel optimisation

I built a mixed-integer model that picks whole packs from available stock to meet nutrition and variety targets at the lowest cost.[^study]

In the five-product example, limiting any one product to half the calories raises the minimum cost from **£5.30 to £5.90**. The cheapest parcel under that rule contains two packs of Grain A, three of Pulse B and one of Protein E.

The original spreadsheet is unavailable. All figures here come from a synthetic catalogue.

## What makes a parcel expensive?

The [catalogue](examples/synthetic-foods.csv) has eight packs of each product. Taking zero to eight of each gives 59,049 possible combinations. Only 713 meet the [policy](examples/synthetic-policy.json), and just one costs £5.90. Here’s what happens when one rule or stock level changes.

| Scenario | Minimum cost | What changes |
| --- | ---: | --- |
| Original policy | £5.90 | 1,900 kcal across three categories |
| Lift the 50% limit on calories from one product | £5.30 | Grain A supplies 1,200 of 1,900 kcal |
| Require four categories | £6.00 | Two packs of Vegetable C replace one Pulse B |
| Run out of Pulse B | £7.20 | The parcel uses all eight packs of Vegetable C |
| Run out of Protein E | Infeasible | No combination reaches the minimum share of energy from fat |

The last result follows directly from the catalogue. Of the remaining foods, Grain A gets 18% of its energy from fat, Pulse B gets 12%, and the others get less. Grain A can supply at most half the calories. Even a 50–50 split with Pulse B only just reaches the 15% minimum. A compulsory third category pushes the share below it.

## Inside the model

[foodbank.py](foodbank.py) keeps the formulation and the solver separate. `build_model` creates one nonnegative integer variable per product. It minimises cost in whole pennies, limits quantities by stock and sets excluded products to zero. Every policy bound applies to the whole parcel.

Two choices keep the constraint matrix small.

- **Calorie shares.** For $x_i$ packs with $a_i$ calories each, define total calories $C = \sum_i a_i x_i$ once. A product cap then needs only $a_i x_i \le 0.5 C$ per row. For 100 products with positive calories, that takes 301 nonzero coefficients including the defining equality, compared with 10,000 if you expand the total in each row. The fat constraint uses the same total, $0.15 C \le 9 F \le 0.35 C$, where $F$ is grams of fat.
- **Variety.** Each category gets a binary variable $y_c$ with $y_c \le \sum_{i \in c} x_i$. An empty category must have $y_c = 0$. Requiring $\sum_c y_c \ge 3$ is enough. The model only needs to identify three represented categories, so there is no need for a big-M bound in the reverse direction.

`solve_parcel` calls CBC through PuLP. It checks that the search reached an optimum, recomputes totals from the package counts and checks feasibility before returning a parcel.

[Exhaustive search](tests/test_foodbank.py) gives an independent check on small instances. It caught a case where the earlier model and CBC 2.10.3 reported £3.44 as optimal even though £2.20 was feasible. The three-product case is small enough to check by hand. Run it with `python -m pip install pytest` and `python -m pytest -q`.

## Reproduce the comparison

Use Python 3.12. Run these commands from the repository root.

```sh
python -m pip install -r requirements.txt
python foodbank.py
python foodbank.py --exclude "Pulse B"
python foodbank.py --exclude "Protein E"
```

The last command returns `Infeasible` with exit code 1. To try the other two scenarios, remove `max_item_calorie_fraction` or change `min_categories` to 4 in separate copies of the policy. Pass each copy with `--policy`.

For your own data, use `--catalogue foods.csv` or the first sheet of an `.xlsx` workbook. Follow the example headers and keep all values per package. Give different pack sizes distinct names. Policy pairs are inclusive lower and upper bounds, with `null` for an open end. The example policy is for testing the model and has no dietary significance.

[^study]: I led the optimisation work for a study at Woking Foodbank with Shiv Barua, Koby Reiss Din and Jack Wickham from July to October 2024. I imported the model into Git in February 2026 and built the synthetic example later that year.
