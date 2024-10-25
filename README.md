# Food Bank Parcel Optimisation with Linear Programming

This repository accompanies the preprint **“A detailed study of Food Bank’s resource allocation and optimisation of nutrition using linear programming”**.

## Project summary

Food banks are essential for addressing food insecurity, but standardised allocation forms can miss two practical constraints:

1. **Nutrition**: parcels can be calorie-sufficient while still being imbalanced (e.g., high sugar/salt, low variety).
2. **Operations**: allocation can be *recipe-like* rather than *inventory- and recipient-aware*.

We collected primary observations of the Trussell Trust Woking food bank’s allocation process, used those to estimate an **average parcel** and then built an optimisation model that chooses quantities of available items to produce a parcel that is **(i) nutritionally constrained** and **(ii) cost-minimising**, while allowing personalisation via recipient details.

The included `foodbank.py` constructs and solves this optimisation model using **PuLP**.

## Results highlight (from the paper)

Using observed parcel composition as a baseline, the preprint reports that optimised parcels can be **~53–55% cheaper** while meeting nutritional constraints, e.g. the median-male 9-day parcel comparison shows the optimised parcel cost dropping from ~£26.52 to ~£12.03 alongside improvements such as lower sugars and saturates and higher fibre.

## Citation

If you use this repository, please cite the original preprint:

```bibtex
@misc{foodbank_lp_preprint,
  title        = {A detailed study of Food Bank's resource allocation and optimisation of nutrition using linear programming},
  author       = {Barua, Shiv and Reiss Din, Koby and Khan, Taha and Wickham, Jack},
  note         = {Preprint}
}
```
