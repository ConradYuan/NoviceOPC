# Third-party licenses

NoviceOPC's own code is under the **MIT + No Capture License (MITNC-1.1)** — MIT-style terms for everyone except
"Excluded Parties" (AI labs that cap public research or VIP-gate frontier models while keeping their own models free).
The text is the upstream canonical one, `LICENSE` at https://github.com/the-shop/mitnc (v1.1 tag), with only the
copyright line replaced; packaging metadata names it `LicenseRef-MITNC-1.1`. It is a source-available license, not
OSI open source.

That license covers only the files the NoviceOPC contributors wrote: it cannot, and does not, reach any component
listed below. The vendored LithoMask kernel in particular stays under plain MIT, unchanged, with its original notice
kept in `src/noviceopc/kernel/LICENSE-LITHOMASK`.

NoviceOPC bundles or depends on the following.

## Bundled source

| Component | Version | License | Where |
| --- | --- | --- | --- |
| [LithoMask](https://github.com/AtharvSagare/LithoMask) | v1.0.0 (`e4ca87d2df126f7de57d51f43bfc465724fab491`) | MIT | `src/noviceopc/kernel/`, full text in `src/noviceopc/kernel/LICENSE-LITHOMASK` |

The vendored kernel is kept byte-identical to upstream apart from one documented change in
`Imager.image_from_transmission()` (division by the clear-field response), which is described in `README.md`.

## Runtime dependencies

| Package | License | Used for |
| --- | --- | --- |
| PySide6-Essentials (Qt for Python) | LGPL-3.0-only | the graphical editor |
| NumPy | BSD-3-Clause | arrays, FFT |
| SciPy | BSD-3-Clause | special functions, interpolation |
| Shapely | BSD-3-Clause | polygon geometry, symmetric difference for incremental rasterisation |
| contourpy | BSD-3-Clause | printed-contour extraction |
| gdstk | BSL-1.0 (Boost Software License) | reading and writing GDSII |

PySide6 is LGPL-3.0, which is why the planned Windows installer ships a `onedir` build without UPX packing: the Qt
libraries stay replaceable by the user.

## Build and development tools

| Package | License |
| --- | --- |
| hatchling | MIT |
| pytest | MIT |
| ruff | MIT |
| mypy | MIT |
