# Built-in materials: what the numbers are

Each built-in material (`src/irsense/scene.py`, `MATERIALS`) has two spectral parts and four thermal
constants.

* **Shortwave, 0.9–2.5 µm:** the *reflectance* ρ at ten wavelengths (0.9, 1.0, 1.1, 1.25, 1.4, 1.6, 1.8,
  1.95, 2.2, 2.5 µm). The model stores emissivity ε = 1 − ρ (Kirchhoff's law for an opaque surface), so one
  table runs from the SWIR through the LWIR and a material's reflected sunlight and emitted heat stay
  consistent. Between points the table is linear in wavelength.
* **Thermal infrared, 3–14 µm:** emissivity at sixteen wavelengths (unchanged from the earlier phases).
* Broadband solar albedo, thermal conductivity, volumetric heat capacity, moisture availability and
  roughness length, which drive the surface energy balance.

## Provenance and honesty

The shortwave tables are **constructed, not copied.** I wrote each from the well-known qualitative shape of
the material's spectrum (for example: the vegetation near-infrared plateau and its dips at the 1.4 and
1.9 µm water bands; soils rising with wavelength and a clay dip near 2.2 µm; water and wet soil nearly
black beyond 1 µm; snow bright at 0.9 µm and nearly black beyond 1.6 µm). The shapes are described in the
public spectral libraries below. **No value was read from those libraries, and none was compared with them,
because the libraries were not reachable from the build environment.** Treat every number as a plausible
illustration (±0.05–0.1 in reflectance) and replace it with a measured spectrum for any real trade study:
the CSV loader (`scene.materials: {name: {csv: file.csv, …}}`, columns `wavelength_um, emissivity`) takes
ε = 1 − ρ directly.

Where the shapes are described:

* R. N. Clark et al., *USGS Digital Spectral Library splib06a*, USGS Data Series 231 (2007).
* A. M. Baldridge et al., "The ASTER spectral library version 2.0", *Remote Sens. Environ.* 113, 711 (2009).
* S. K. Meerdink et al., "The ECOSTRESS spectral library version 1.0", *Remote Sens. Environ.* 230, 111196 (2019).

## Known limits

* Snow has no melt or latent-heat treatment, so the surface energy balance can put it above 273.15 K,
  which is not physical. Use a fixed target or background temperature for snow scenes.
* Reflectance here is Lambertian plus the material's specular fraction. There is no bidirectional
  reflectance (hot spot, forward-scatter glint off vegetation or sea), and no angular emissivity.
* The thermal constants are representative literature ranges, not measurements of any particular surface.
