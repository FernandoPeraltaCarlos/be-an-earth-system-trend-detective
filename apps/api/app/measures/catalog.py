"""Catalog of self-guided precipitation, temperature and combined measures
(precipitation adapted from imerg_mexico/measures.py).

The user picks PLACE × MEASURE × MONTHS/SEASON × YEARS; every result carries its uncertainty, its
test and a CONFIDENCE LEVEL fixed by how many complete years support it, not by what the user hopes to see.
"""
from dataclasses import dataclass, field

WET_MM = 1.0        # wet day (WMO/ETCCDI); IMERG produces spurious drizzle below 1 mm
HEAVY_MM = 10.0     # heavy-rain day (ETCCDI R10mm)
ALPHA = 0.05
MIN_YEARS_YEAR_BOOT = 8     # resampling whole years captures interannual variability (ENSO, hurricanes)
BASELINE = (1998, 2020)     # monthly reference period (23 IMERG years; WMO recommends 30)
HOT_Z = 1.0                 # hot/cold month: |z| >= 1 vs the calendar-month baseline (expected 15.9% each side)
HOT_PERCENTILE = 90.0       # hot day / warm night: above the calendar-day 90th percentile (ETCCDI TX90p, TN90p)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class Measure:
    id: str
    name: str
    question: str
    unit: str
    scale: str                 # "monthly" | "daily"
    method: str
    high: int = 20             # years for high confidence
    medium: int = 8            # years for medium confidence (below: descriptive only)
    parameters: list = field(default_factory=list)
    caveat: str = ""
    variable: str = "precipitation"   # "precipitation" | "temperature" | "combined"
    sources: tuple = ()               # local datasets it reads; default: precipitation at `scale`

    def __post_init__(self):
        if not self.sources:
            self.sources = (f"precipitation_{self.scale}",)


T_MONTHLY, T_DAILY = ("temperature_monthly",), ("temperature_daily",)
BOTH_MONTHLY = ("temperature_monthly", "precipitation_monthly")
BOTH_DAILY = ("temperature_daily", "precipitation_daily")
MERRA2_CAVEAT = ("MERRA-2 is a 0.5° × 0.625° reanalysis (~55 km): small municipalities share one cell, and a "
                 "change point near 2001 or 2011 may reflect its production streams rather than the climate.")
DAILY_BASE_CAVEAT = ("Daily temperature covers the IMERG Final days (2014-06 onward). Percentile thresholds come from "
                     "those same years unless a reference period is given, so the overall rate is ~10% by "
                     "construction: the measure shows when and where hot days concentrate. For long-term warming "
                     "use the monthly temperature trend.")


CATALOG = {m.id: m for m in [
    Measure("total", "Accumulated rainfall", "How much does it rain in these months?", "mm", "monthly",
            "Mean and median across years; 95% CI by bootstrapping years; IMERG random error as a bound."),
    Measure("pct_normal", "Percent of normal", "Was this period drier or wetter than normal?", "%", "monthly",
            "Total / median of the reference period; empirical percentile and historical rank (driest since…).",
            caveat="The 1998–2020 reference has 23 years; extreme percentiles (<5% or >95%) are imprecise."),
    Measure("drought", "Drought probability (SPI)", "How often is there meteorological drought?", "% of months", "monthly",
            "SPI-k (gamma per calendar month with a zero mass, fitted to the reference); frequency of SPI ≤ −1 with a "
            "Wilson CI on the effective n (corrects overlapping windows) and a binomial test against the expected 15.9%.",
            parameters=["scale"]),
    Measure("yoy", "Year-over-year change", "How much did it change from the same period last year?", "%", "monthly",
            "Year-over-year % change compared with the distribution of normal year-over-year changes in the reference."),
    Measure("mom", "Month-over-month change vs normal", "Was the change from the previous month larger than usual?", "%",
            "monthly", "Observed % change against the normal climatological change between those two months; percentile "
            "of the ratio in the reference.",
            caveat="Raw month-over-month change is dominated by the seasonal cycle (June is always about +200% over May "
                   "in central Mexico), so it is reported against the normal change."),
    Measure("trend", "Long-term trend", "Is rainfall increasing or decreasing?", "%/decade", "monthly",
            "Sen slope + Hamed-Rao (autocorrelation-corrected Mann-Kendall) on annual totals of the chosen months; "
            "seasonal Mann-Kendall for several months; Pettitt change-point test; minimum detectable trend when not significant.",
            high=25, medium=15,
            caveat="IMERG changes satellite constellation in 2014 (TRMM→GPM); a Pettitt change point near 2014 may be an artifact."),
    Measure("compare_periods", "Compare two periods", "Did rainfall change between period A and B?", "mm", "monthly",
            "Mann-Whitney on annual totals; Hodges-Lehmann shift with 95% CI; Cliff's delta.",
            high=10, medium=5, parameters=["a", "b"]),
    Measure("compare_places", "Compare two places", "Does it rain differently at place A and B?", "mm", "monthly",
            "Wilcoxon signed-rank on paired yearly differences; median difference with 95% CI.",
            high=15, medium=8, parameters=["place2"]),
    Measure("wet_days", "Wet-day probability", "How likely is it to rain on any given day?", "%", "daily",
            "Share of days ≥ threshold; 95% CI by block bootstrap (or by years with ≥ 8 years).",
            high=15, medium=8, parameters=["threshold"]),
    Measure("dry_spell", "Dry days in a row", "How likely is it to go N days in a row without rain?", "%", "daily",
            "Probability that an N-day window has no rain; longest dry spell (CDD) per year.",
            high=15, medium=8, parameters=["days"]),
    Measure("intensity", "Intensity and extremes", "How heavy are the downpours?", "mm", "daily",
            "SDII (mm per wet day), Rx1day and Rx5day per year: median and range.", high=15, medium=8,
            caveat="IMERG at 0.1° smooths local extremes; a rain gauge's Rx1day will be higher."),

    # --- Temperature, monthly (MERRA-2 M2TMNXSLV, 1998 onward) ---------------------------------
    Measure("t_mean", "Mean temperature", "How warm is it in these months?", "°C", "monthly",
            "Mean of the chosen months per year; mean and median across years; 95% CI by bootstrapping years.",
            variable="temperature", sources=T_MONTHLY, caveat=MERRA2_CAVEAT),
    Measure("t_anomaly", "Temperature anomaly", "Was this period warmer or cooler than normal?", "°C", "monthly",
            "Anomaly vs the reference mean (°C) and standardized anomaly (z, reference standard deviation); "
            "empirical percentile, tercile class and rank (warmest since…). Replaces percent of normal: a "
            "percentage of a Celsius value has no physical meaning.",
            variable="temperature", sources=T_MONTHLY, caveat=MERRA2_CAVEAT),
    Measure("heat_months", "Hot-month frequency", "How often are months unusually hot?", "% of months", "monthly",
            "z-score per calendar month vs the reference (monthly anomalies are close to Gaussian, so no gamma/SPI "
            "fit is needed); share of months with z ≥ +1 with a Wilson CI on the effective n (lag-1 autocorrelation "
            "≈ 0.5) and a binomial test against the expected 15.9%. Cold months (z ≤ −1) reported alongside.",
            variable="temperature", sources=T_MONTHLY,
            caveat="The reference period already contains part of the warming, so recent hot-month rates above "
                   "15.9% are the warming signal itself, not a bias. " + MERRA2_CAVEAT),
    Measure("t_trend", "Temperature trend", "Is it getting warmer?", "°C/decade", "monthly",
            "Sen slope (95% CI) + Hamed-Rao Mann-Kendall on yearly means of the chosen months; seasonal "
            "Mann-Kendall for several months; Pettitt change point; minimum detectable trend (Gaussian AR(1) "
            "simulation) when not significant.", high=25, medium=15,
            variable="temperature", sources=T_MONTHLY,
            caveat="A steady trend also produces a Pettitt 'change point' near the middle of the record; read both "
                   "together. " + MERRA2_CAVEAT),
    Measure("t_compare_periods", "Compare two periods (temperature)", "Did temperature change between period A and B?",
            "°C", "monthly", "Mann-Whitney on yearly means; Hodges-Lehmann shift in °C with 95% CI; Cliff's delta.",
            high=10, medium=5, parameters=["a", "b"], variable="temperature", sources=T_MONTHLY),
    Measure("t_compare_places", "Compare two places (temperature)", "Is place B warmer than place A?", "°C", "monthly",
            "Wilcoxon signed-rank on paired yearly differences; median difference in °C with 95% CI.",
            high=15, medium=8, parameters=["place2"], variable="temperature", sources=T_MONTHLY,
            caveat=MERRA2_CAVEAT),

    # --- Temperature, daily (MERRA-2 M2SDNXSLV, IMERG Final days) ------------------------------
    Measure("hot_days", "Hot days", "How often are days unusually hot?", "% of days", "daily",
            "Share of days with Tmax above the calendar-day percentile (5-day window; ETCCDI TX90p) or above a "
            "fixed °C threshold; 95% CI by bootstrapping years (blocks with < 8 years); Hamed-Rao on yearly counts.",
            high=15, medium=8, parameters=["percentile", "temp_threshold"], variable="temperature",
            sources=T_DAILY, caveat=DAILY_BASE_CAVEAT),
    Measure("warm_nights", "Warm nights", "How often do nights stay warm?", "% of days", "daily",
            "Share of days with Tmin above the calendar-day percentile (ETCCDI TN90p) or above a fixed °C threshold "
            "(e.g. 20 °C, ETCCDI TR20); same CI and test as hot days.",
            high=15, medium=8, parameters=["percentile", "temp_threshold"], variable="temperature",
            sources=T_DAILY, caveat=DAILY_BASE_CAVEAT),
    Measure("heat_waves", "Heat waves", "How often do runs of hot days happen?", "events/year", "daily",
            "Runs of ≥ N consecutive hot days (Tmax above the percentile or threshold): events, days in events and "
            "longest run per year; probability of at least one event per season-year.",
            high=15, medium=8, parameters=["percentile", "temp_threshold", "min_run"], variable="temperature",
            sources=T_DAILY, caveat=DAILY_BASE_CAVEAT),
    Measure("temp_extremes", "Temperature extremes", "How hot do days get and how cold do nights get?", "°C",
            "daily", "TXx (hottest day), TNx (warmest night), TNn (coldest night) and mean diurnal range (DTR) per "
            "year: median and range.", high=15, medium=8, variable="temperature", sources=T_DAILY,
            caveat="A 0.5° reanalysis smooths local extremes; station TXx will be higher."),

    # --- Combined temperature × precipitation ---------------------------------------------------
    Measure("heat_rain_corr", "Heat–rain relationship", "Are drier periods hotter here?", "Spearman ρ", "monthly",
            "Spearman correlation between temperature anomalies (z) and SPI-1 in the chosen months, both linearly "
            "detrended so shared warming/drying trends do not create a link; p-value on the effective n "
            "(Bretherton et al. 1999); 95% CI by bootstrapping years. Also one pair per year (seasonal mean "
            "temperature vs seasonal rain) and the Theil-Sen response in °C per 10% rain deficit.",
            variable="combined", sources=BOTH_MONTHLY,
            caveat="Raw millimetres vs degrees would mostly correlate the seasonal cycle (both peak in summer), so "
                   "anomalies are compared. Correlation is not causation: clouds and soil moisture act both ways."),
    Measure("hot_dry_months", "Hot and dry months", "How often are months both hot and dry?", "% of months",
            "monthly", "Compound months with temperature z ≥ +1 and SPI-k ≤ −1; frequency vs the frequency expected "
            "if heat and drought were independent (likelihood multiplication factor); one-sided permutation test "
            "shuffling whole years of temperature against rainfall (keeps seasonality and within-year persistence).",
            parameters=["scale"], variable="combined", sources=BOTH_MONTHLY,
            caveat="Warming raises the hot-month rate over time; the independence benchmark uses the same years, so "
                   "the factor isolates the heat–drought coupling."),
    Measure("hot_dry_days", "Heat during dry stretches", "Are hot days more likely inside dry stretches?", "ratio",
            "daily", "Hot day = Tmax above the calendar-day percentile or a fixed threshold; dry stretch = day inside "
            "a run of ≥ N days with < 1 mm (IMERG Final). Risk ratio P(hot | dry stretch) / P(hot | otherwise), "
            "Tmax anomaly difference in °C; permutation test shuffling whole season-years; CI by bootstrapping years.",
            high=15, medium=8, parameters=["percentile", "temp_threshold", "days"], variable="combined",
            sources=BOTH_DAILY, caveat=DAILY_BASE_CAVEAT),
    Measure("heat_rain_map", "Heat and rain map comparison", "Where inside this area do heat and dryness coincide?",
            "per cell", "monthly",
            "On the MERRA-2 cells covering the area, up to the whole country (IMERG remapped into each cell by "
            "shared area, so coverage matches the precipitation map): temperature anomaly (°C) and "
            "rain as % of normal for the chosen months and years, their spatial Spearman correlation, and per-cell "
            "heat–rain correlation (detrended z vs SPI-1) with Benjamini-Hochberg false-discovery control.",
            variable="combined", sources=BOTH_MONTHLY,
            caveat="Neighbouring cells are not independent, so the spatial correlation is descriptive (no p-value). "
                   "Needs an area covering several ~55 km cells; points are not supported."),
]}


def confidence(n_years: int, measure: Measure) -> str:
    if n_years < 3:
        return "unavailable"
    if n_years < measure.medium:
        return "low"
    return "high" if n_years >= measure.high else "medium"


CONFIDENCE_NOTE = {
    "high": "Enough years to estimate year-to-year variability and test significance.",
    "medium": "Useful result with wide CIs; significance only detects large differences.",
    "low": "Descriptive only: too few years to claim differences or trends (significance is not reported).",
    "unavailable": "Not enough complete years for this measure.",
}

# Seasons by scale (complementary, no overlap within each scale):
#   daily   -> exact official cut: rainy 15 May–15 Nov / dry 16 Nov–14 May
#   monthly -> whole months:       rainy May–Nov        / dry Dec–Apr
# With whole months the rainy season includes 1–14 May and 16–30 Nov (~5% more rain than the official cut)
# and the dry season leaves them out (~34% less): the accepted trade-off of the long monthly record.
# Anomalies and trends stay comparable across years because the bias is nearly constant.
SEASONS = {
    "rainy": {"daily": "Rainy season (15 May–15 Nov)", "monthly": "Rainy season (May–Nov)",
              "months": [5, 6, 7, 8, 9, 10, 11]},
    "dry": {"daily": "Dry season (16 Nov–14 May)", "monthly": "Dry season (Dec–Apr)",
            "months": [12, 1, 2, 3, 4]},
}

def month_label(months) -> str:
    months = list(months)
    if len(months) == 12:
        return "full year"
    if len(months) > 2:
        return f"{MONTHS[months[0] - 1]}–{MONTHS[months[-1] - 1]}"
    return ", ".join(MONTHS[m - 1] for m in months)
