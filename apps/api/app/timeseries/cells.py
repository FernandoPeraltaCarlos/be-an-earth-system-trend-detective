import numpy as np

KM_PER_DEG = 111.195


def nearest_valid_cell(lat: np.ndarray, lon: np.ndarray, valid: np.ndarray,
                       latitude: float, longitude: float, max_km: float = 30) -> tuple[int, int]:
    """Nearest grid cell WITH observations. On the coast the exact cell may be sea (masked);
    the closest land cell within `max_km` is used instead and reported to the caller."""
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    distance2 = np.where(valid, (la - latitude) ** 2 + ((lo - longitude) * np.cos(np.deg2rad(latitude))) ** 2, np.inf)
    i, j = np.unravel_index(np.argmin(distance2), distance2.shape)
    if not np.isfinite(distance2[i, j]) or np.sqrt(distance2[i, j]) * KM_PER_DEG > max_km:
        raise ValueError(f"No grid cell with observations within {max_km:g} km of this point.")
    return int(i), int(j)
