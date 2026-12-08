from datetime import date, timedelta

from app.datasets.imerg import LATE_BIAS, ImergDataset, final_end, late_flags
from app.datasets.zonal import ZonalDataset
from app.providers.base import MonthlyData
from app.services.precipitation import monthly_from_daily
from app.timeseries.extract import extract, extract_region
from app.timeseries.polygon import extract_polygon


class LocalProvider:
    def __init__(self, grid: ImergDataset, zonal: ZonalDataset, maximum=10_000_000):
        self.grid, self.zonal = grid, zonal
        self.maximum = maximum

    def query(self, location: dict, start: date, end: date) -> MonthlyData:
        with self.grid.lock:
            ds = self.grid.open()
            source = ds.attrs.get("source", "NASA GPM IMERG daily Final V07")
            # Series and statistics use IMERG Final only; preliminary Late days stay on the maps.
            last_final = final_end(ds)
            if last_final is None or start > last_final.date():
                cutoff = last_final.date().isoformat() if last_final is not None else "the first day"
                raise ValueError(f"There is no IMERG Final data after {cutoff}. Later dates only have preliminary "
                                 f"IMERG Late data, which is shown on the maps but not used in series or statistics. "
                                 f"{LATE_BIAS} Choose dates up to {cutoff}.")
            trimmed = end > last_final.date()
            end = min(end, last_final.date())
            if location["type"] == "region":
                zones = self.zonal.open()
                daily, spatial, warnings = extract_region(zones, location["code"], start, end)
                source += f"; {zones.attrs['boundaries']}"
            elif location["type"] == "polygon":
                daily, spatial, warnings = extract_polygon(ds, location, start, end, self.maximum)
            else:
                daily, spatial, warnings = extract(ds, location, start, end, self.grid.valid_cells())
            flags = late_flags(ds).reindex(daily.index, fill_value=False)
        marked = flags & daily.notna()
        product = "GPM_3IMERGDF_07 + GPM_3IMERGDL_07" if marked.any() else "GPM_3IMERGDF_07"
        if trimmed:
            warnings.insert(0, f"The series ends on {end.isoformat()}, the last IMERG Final day. Later days are "
                               "preliminary IMERG Late and are shown only on the maps.")
        warnings.append("Local daily Final is not assumed equivalent to monthly GPM_3IMERGM_07.")
        return MonthlyData(
            monthly_from_daily(daily, flags), source, product, "local", spatial,
            daily.index[0].date(), daily.index[-1].date(), warnings, "mm/day",
            marked.index[marked][0].date() if marked.any() else None,
            daily, flags,
        )
