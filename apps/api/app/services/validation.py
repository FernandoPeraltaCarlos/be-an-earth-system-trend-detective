from app.providers.base import MonthlyData
from app.services.precipitation import aggregate_totals


def compare_monthly(earth_engine: MonthlyData, giovanni: MonthlyData) -> dict:
    if earth_engine.product != giovanni.product or earth_engine.product != "GPM_3IMERGM_07":
        raise ValueError("Comparison requires identical IMERG Monthly V07 products.")
    joined = earth_engine.frame.value.rename("earth_engine_mm").to_frame().join(
        giovanni.frame.value.rename("giovanni_mm"), how="outer",
    )
    complete = joined.dropna()
    differences = complete.earth_engine_mm - complete.giovanni_mm
    annual = aggregate_totals(earth_engine.frame, "annual").value.rename("earth_engine_mm").to_frame().join(
        aggregate_totals(giovanni.frame, "annual").value.rename("giovanni_mm"), how="outer",
    ).dropna()
    return {
        "status": "compared" if len(complete) else "no_comparable_observations",
        "product": earth_engine.product, "units": "mm",
        "earth_engine_observations": int(joined.earth_engine_mm.notna().sum()),
        "giovanni_observations": int(joined.giovanni_mm.notna().sum()),
        "paired_observations": len(complete),
        "unpaired_or_missing_months": [str(stamp.date()) for stamp in joined.index[joined.isna().any(axis=1)]],
        "mean_absolute_difference_mm": float(differences.abs().mean()) if len(complete) else None,
        "maximum_absolute_difference_mm": float(differences.abs().max()) if len(complete) else None,
        "monthly_differences": [
            {"date": str(stamp.date()), "earth_engine_mm": float(row.earth_engine_mm),
             "giovanni_mm": float(row.giovanni_mm), "difference_mm": float(row.earth_engine_mm - row.giovanni_mm)}
            for stamp, row in complete.iterrows()
        ],
        "annual_differences": [
            {"year": int(stamp.year), "earth_engine_mm": float(row.earth_engine_mm),
             "giovanni_mm": float(row.giovanni_mm), "difference_mm": float(row.earth_engine_mm - row.giovanni_mm)}
            for stamp, row in annual.iterrows()
        ],
        "interpretation": "Consistency comparison, not independent validation of NASA observations. No acceptance tolerance has been established.",
    }
