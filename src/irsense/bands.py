"""Band presets for cooled photon imagers: detector-family defaults applied as config overrides.

A preset only sets starting values; every value stays user-editable.  Numbers are generic,
illustrative values for each detector family, not any specific product.
"""
from __future__ import annotations

BAND_PRESETS = {
    "SWIR": dict(
        label="SWIR 0.9–1.7 µm", enabled=False, families="InGaAs, extended InGaAs",
        reason="Needs the band model extended to 0.9 µm, a tabulated solar spectrum and reflectance spectra "
               "(planned); the model is fitted for 2–14 µm only.",
        overrides={}),
    "MWIR": dict(
        label="MWIR 3.4–5.0 µm", enabled=True, families="InSb, MCT, T2SL (cooled)",
        overrides=dict(
            band=dict(name="MWIR", lambda_min_um=3.4, lambda_max_um=5.0, edge_width_um=0.05),
            detector=dict(kind="photon", qe_peak=0.75, qe_cut_on_um=1.0, qe_cut_off_um=5.3, qe_edge_um=0.08,
                          dark_current_e_s=2.0e4, read_noise_e=40.0, full_well_e=1.0e7,
                          integration_time_ms="auto", max_integration_ms=10.0))),
    "LWIR": dict(
        label="LWIR 8–12 µm", enabled=True, families="MCT, T2SL (cooled)",
        overrides=dict(
            band=dict(name="LWIR", lambda_min_um=8.0, lambda_max_um=12.0, edge_width_um=0.1),
            detector=dict(kind="photon", qe_peak=0.65, qe_cut_on_um=1.0, qe_cut_off_um=12.4, qe_edge_um=0.3,
                          dark_current_e_s=3.0e7, read_noise_e=300.0, full_well_e=2.0e7,
                          integration_time_ms="auto", max_integration_ms=2.0))),
}
