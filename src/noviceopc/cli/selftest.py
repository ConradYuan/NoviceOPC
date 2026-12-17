"""Physics self-checks: ``noviceopc selftest``.

Every check compares the imaging / resist / EPE code against an independent reference (analytic formula, brute-force
Abbe summation, symmetry or scale invariance). A failure means the kernel cannot be trusted, not merely that a number
drifted.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np
from scipy.special import erf

from ..kernel.geometry import bbox_of, rectangle
from ..kernel.opc.common import ProcessModel, measure_epe
from ..kernel.optics import Grid, Imager, Source, pupil, transmission_from_polygons
from ..kernel.resist import ConstantThreshold, convolve_kernel
from ..process.recipe import Optics, Recipe, layout_extent

LAMBDA = 193.0
NA = 1.35


@dataclass
class Result:
    name: str
    ok: bool
    detail: str
    seconds: float
    table: str = ""                # optional multi-line table printed under the one-line result


def _imager(source: Source, kernel_nm: float, pixel: float, energy: float = 1.0, na: float = NA, **kw) -> Imager:
    nk = int(round(kernel_nm / pixel))
    return Imager(wavelength=LAMBDA, na=na, source=source, kernel_nm=nk * pixel, energy=energy,
                  max_kernels=100000, **kw)


def _binary(rng: np.random.Generator, n: int) -> np.ndarray:
    return (rng.random((n, n)) > 0.5).astype(complex)


# ======================================================================================
# 1. clear field
# ======================================================================================
def check_clear_field() -> tuple[bool, str]:
    """An all-clear mask must image to I = 1 for every source, aberration set and grid, including a grid smaller than
    the kernel domain (where the real-space kernels get cropped)."""
    worst = 0.0
    sources = (Source.annular(0.6, 0.8), Source.quasar(0.5, 0.9), Source.conventional(0.8))
    aberrations: tuple[dict[str, float], ...] = ({}, {"coma_x": 0.05, "astig45": 0.02, "spherical": 0.03},
                                              {"trefoil_y": 0.01, "coma_y": -0.02})
    for src in sources:
        for ab in aberrations:
            im = Imager(wavelength=LAMBDA, na=NA, source=src, aberrations=ab, defocus_nm=40.0, energy=0.95)
            for shape, boundary in (((256, 256), "periodic"), ((256, 256), "padded"), ((384, 384), "periodic")):
                img = im.image_from_transmission(np.ones(shape, dtype=complex), 4.0, boundary=boundary)
                worst = max(worst, float(np.max(np.abs(img - 1.0))))
    im = Imager(wavelength=LAMBDA, na=NA, source=Source.annular(0.6, 0.8), energy=0.99)   # cropped-kernel regression
    img = im.image_from_transmission(np.ones((256, 256), dtype=complex), 4.0, boundary="periodic")
    worst = max(worst, float(np.max(np.abs(img - 1.0))))
    return worst < 1e-9, f"max |I - 1| = {worst:.2e} over 28 configurations"


# ======================================================================================
# 2. SOCS vs brute-force Abbe
# ======================================================================================
def check_socs_vs_abbe() -> tuple[bool, str]:
    """Full-rank SOCS on a grid equal to the kernel domain must reproduce the direct source-point summation."""
    pixel, n = 8.0, 100
    im = _imager(Source.annular(0.6, 0.8), n * pixel, pixel)
    t = _binary(np.random.default_rng(0), n)
    a = im.image_from_transmission(t, pixel, boundary="periodic")
    b = im.abbe_image(t, pixel)
    rel = float(np.max(np.abs(a - b)) / np.max(np.abs(b)))
    return rel < 1e-9, f"max relative difference = {rel:.2e} ({im.kernels(pixel).n} kernels vs Abbe)"


# ======================================================================================
# 3. coherent isolated edge
# ======================================================================================
def _coherent_edge_periodic(n: int, pixel: float, kernel_nm: float):
    """A periodic 0/1 step with its edge on a pixel boundary; returns (x, I, reference)."""
    L = n * pixel
    im = _imager(Source.conventional(0.0), kernel_nm, pixel)
    t = np.zeros((n, n), dtype=complex)
    t[:, n // 2:] = 1.0
    img = im.image_from_transmission(t, pixel, boundary="periodic")[0]
    x = (np.arange(n) + 0.5) * pixel
    K = int(math.floor(NA / LAMBDA * L))
    amp = np.full(n, 0.5)
    for k in range(1, K + 1, 2):
        amp -= 2.0 / math.pi * np.sin(2.0 * math.pi * k * x / L) / k
    return x, img, amp ** 2


def check_coherent_edge() -> tuple[bool, str]:
    """Coherent (point source) image of a step edge against the analytic Fourier series of the periodic step.
    Exact configuration (grid == kernel domain), then a 4x larger grid where the kernels are zero-padded - there the
    residual is the kernel-truncation approximation itself (a coherent kernel decays like J1(x)/x), not a code error."""
    _, img, ref = _coherent_edge_periodic(256, 4.0, 1024.0)
    exact = float(np.max(np.abs(img - ref)))
    _, I4, ref4 = _coherent_edge_periodic(1024, 4.0, 1024.0)
    trunc = float(np.max(np.abs(I4 - ref4)))
    ok = exact < 1e-3 and trunc < 0.1
    return ok, (f"max |I - analytic| = {exact:.2e} (grid = kernel domain, exact); {trunc:.2e} "
                f"(4x larger grid, kernels zero-padded: truncation approximation)")


# ======================================================================================
# 4. resolution cutoff
# ======================================================================================
def _grating_modulation(n: int, pixel: float, period_px: int) -> float:
    im = _imager(Source.annular(0.6, 0.8), n * pixel, pixel)
    idx = np.arange(n)
    t = np.zeros((n, n), dtype=complex)
    t[:, (idx % period_px) < period_px // 2] = 1.0
    row = im.image_from_transmission(t, pixel, boundary="periodic")[n // 2]
    return float((row.max() - row.min()) / (row.max() + row.min()))


def check_resolution_cutoff() -> tuple[bool, str]:
    """A 1:1 grating cannot modulate below pitch = lambda / (NA (1 + sigma_out)); above it the modulation is large."""
    n, pixel = 144, 4.0
    src = Source.annular(0.6, 0.8)
    cutoff = LAMBDA / (NA * (1 + src.sigma_out))
    above = _grating_modulation(n, pixel, 24)          # 96 nm  > cutoff
    below = _grating_modulation(n, pixel, 16)          # 64 nm  < cutoff
    ok = above > 0.05 and below < 1e-10
    return ok, f"cutoff pitch {cutoff:.1f} nm: modulation {above:.3f} at 96 nm, {below:.2e} at 64 nm"


# ======================================================================================
# 5. defocus
# ======================================================================================
def check_defocus() -> tuple[bool, str]:
    """z = 0 must equal no defocus, I(+z) must equal I(-z) for a real mask (conjugating an even pupil leaves the
    intensity unchanged), and the phase must be the exact high-NA form n z (cos(theta) - 1) / lambda, which reduces to
    the paraxial -z lambda f^2 / (2 n) at small NA. The absolute sign of z stays unobservable for real masks."""
    rng = np.random.default_rng(3)
    t = _binary(rng, 120)
    base = Imager(wavelength=LAMBDA, na=NA, source=Source.annular(0.6, 0.8), kernel_nm=480.0, energy=0.95)
    I0 = base.image_from_transmission(t, 4.0, boundary="periodic")
    Iz = Imager(wavelength=LAMBDA, na=NA, source=Source.annular(0.6, 0.8), kernel_nm=480.0, energy=0.95,
                defocus_nm=0.0).image_from_transmission(t, 4.0, boundary="periodic")
    zero = float(np.max(np.abs(I0 - Iz)))

    z = 60.0
    Ip = Imager(wavelength=LAMBDA, na=NA, source=Source.annular(0.6, 0.8), kernel_nm=480.0, energy=0.95,
                defocus_nm=z).image_from_transmission(t, 4.0, boundary="periodic")
    Im = Imager(wavelength=LAMBDA, na=NA, source=Source.annular(0.6, 0.8), kernel_nm=480.0, energy=0.95,
                defocus_nm=-z).image_from_transmission(t, 4.0, boundary="periodic")
    sym = float(np.max(np.abs(Ip - Im)))

    na_small, lam, zz, n_img = 0.05, LAMBDA, 200.0, 1.0
    f = np.linspace(-na_small / lam, na_small / lam, 201)
    FX, FY = np.meshgrid(f, f)
    H = pupil(FX, FY, lam, na_small, defocus_nm=zz, n_image=n_img)
    s2 = np.clip((lam * np.hypot(FX, FY) / n_img) ** 2, 0.0, 0.999999)
    exact = np.hypot(FX, FY) <= na_small / lam * (1 + 1e-12)
    H_exact = exact * np.exp(2j * np.pi * n_img * zz * (np.sqrt(1.0 - s2) - 1.0) / lam)
    H_parax = exact * np.exp(2j * np.pi * (-zz * lam * (FX ** 2 + FY ** 2) / (2.0 * n_img)))
    d_exact = float(np.max(np.abs(H - H_exact)))
    d_parax = float(np.max(np.abs(H - H_parax)))
    ok = zero == 0.0 and sym < 1e-12 and d_exact < 1e-12 and d_parax < 1e-4
    return ok, (f"z=0 vs none {zero:.1e}; I(+z)-I(-z) {sym:.1e}; pupil vs exact {d_exact:.1e}; "
                f"pupil vs paraxial {d_parax:.1e} at NA {na_small}")


# ======================================================================================
# 6. mirror symmetry
# ======================================================================================
def check_mirror_symmetry() -> tuple[bool, str]:
    """An even pupil and an even source give a mirror-symmetric image of a mirror-symmetric mask."""
    n, pixel = 120, 4.0
    im = _imager(Source.annular(0.6, 0.8), n * pixel, pixel)
    t = _binary(np.random.default_rng(7), n)
    a = im.image_from_transmission(t, pixel, boundary="periodic")
    b = im.image_from_transmission(t[:, ::-1], pixel, boundary="periodic")
    err = float(np.max(np.abs(a - b[:, ::-1])))
    return err < 1e-10, f"max |I(t) - mirror(I(mirror(t)))| = {err:.2e}"


# ======================================================================================
# 7. resist diffusion
# ======================================================================================
def check_resist_diffusion() -> tuple[bool, str]:
    """A Gaussian diffusion of a step must give the error-function profile 0.5 (1 + erf(x / (sigma sqrt(2))))."""
    n, pixel, sigma = 400, 2.0, 40.0
    edge = n * pixel / 2.0
    x = (np.arange(n) + 0.5) * pixel
    A = np.zeros((n, n))
    A[:, x >= edge] = 1.0
    F = convolve_kernel(A, sigma, pixel, order=0)[n // 2]
    ref = 0.5 * (1.0 + erf((x - edge) / (sigma * math.sqrt(2.0))))
    err = float(np.max(np.abs(F - ref)))
    return err < 1e-3, f"max |F - erf profile| = {err:.2e} (sigma {sigma:.0f} nm, pixel {pixel:.0f} nm)"


# ======================================================================================
# 8. 4x demagnification
# ======================================================================================
def check_demagnification() -> tuple[bool, str]:
    """Simulating a mask at 4x with lambda scaled by 4 is the same dimensionless problem as the wafer-side simulation,
    which is what a 4x reduction scanner does."""
    n, mag = 120, 4.0
    t = _binary(np.random.default_rng(11), n)
    src = Source.annular(0.6, 0.8)
    wafer = _imager(src, n * 4.0, 4.0).image_from_transmission(t, 4.0, boundary="periodic")
    mask = Imager(wavelength=LAMBDA * mag, na=NA, source=src, kernel_nm=n * 4.0 * mag, energy=1.0,
                  max_kernels=100000).image_from_transmission(t, 4.0 * mag, boundary="periodic")
    err = float(np.max(np.abs(wafer - mask)))
    return err < 1e-10, f"max |I(wafer) - I(mask at 4x)| = {err:.2e}"


# ======================================================================================
# 9. EPE
# ======================================================================================
def check_epe() -> tuple[bool, str]:
    """EPE is measured along the outward normal from the target edge to the printed contour, so moving the target by d
    while the mask stays put must change the EPE by -d * n (sign and sub-pixel accuracy)."""
    pm = ProcessModel(Imager(wavelength=LAMBDA, na=NA, source=Source.annular(0.6, 0.8), energy=0.95),
                      ConstantThreshold(0.3), "clear_field", pixel=8.0, margin=320.0)
    mask = [rectangle(-45.0, -600.0, 45.0, 600.0)]
    grid = pm.grid_for(mask)
    pr = pm.simulate(mask, grid)

    def epe(shift: float) -> np.ndarray:
        pts = np.array([[-45.0 + shift, 0.0], [45.0 + shift, 0.0]])
        nrm = np.array([[-1.0, 0.0], [1.0, 0.0]])
        return measure_epe(pr.field, pr.level, grid, pts, nrm, pm.inside_feature, search=150.0)

    d = 3.7
    e0, e1 = epe(0.0), epe(d)
    expected = -d * np.array([-1.0, 1.0])
    err = float(np.max(np.abs((e1 - e0) - expected)))
    return err < 0.1, (f"EPE {e0[0]:+.2f} / {e0[1]:+.2f} nm; target moved {d} nm in +x the EPE changes by "
                       f"{(e1 - e0)[0]:+.3f} / {(e1 - e0)[1]:+.3f} nm, expected "
                       f"{expected[0]:+.1f} / {expected[1]:+.1f} "
                       f"(max error {err:.3f} nm)")



# ======================================================================================
# 10. what each quality tier costs in accuracy
# ======================================================================================
TIERS = (("draft", 0.90), ("standard", 0.95), ("high", 0.99))
SOURCES = (("coherent", Source.conventional(0.0)), ("conventional .5", Source.conventional(0.5)),
           ("annular .6-.8", Source.annular(0.6, 0.8)), ("dipole .2-.9", Source.dipole(0.2, 0.9)))


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """A plain-text table: every column as wide as its widest cell, two spaces apart."""
    widths = [max([len(header[i])] + [len(row[i]) for row in rows]) for i in range(len(header))]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(header)).rstrip(),
             "  ".join("-" * width for width in widths)]
    lines += ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows]
    return "\n".join(lines)


def _truncation_patterns(n: int, pixel: float) -> dict[str, np.ndarray]:
    """Two masks to measure on: a 1:1 grating (what a layout looks like) and a random binary (the worst case)."""
    side = n * pixel
    grid = Grid(-0.5 * side, -0.5 * side, n, n, pixel)
    pitch, width = side / 4.0, side / 8.0
    grating = [rectangle(-0.5 * side + i * pitch, -0.5 * side, -0.5 * side + i * pitch + width, 0.5 * side)
               for i in range(4)]
    return {"grating 1:1": transmission_from_polygons(grating, grid, "clear_field", supersample=4),
            "random 50%": _binary(np.random.default_rng(0), n)}


def truncation_error(pattern: np.ndarray, pixel: float, source: Source,
                     energy: float) -> tuple[float, float, int]:
    """(max, rms) relative intensity error of the truncated SOCS image against the Abbe sum, and the kernels kept.

    The pattern must fill the kernel domain exactly (side = pixel * n = kernel_nm): there the full-rank SOCS image
    equals the Abbe sum to machine precision, so whatever is left is the truncation the tier asked for -- not the
    boundary, not the rasterisation."""
    n = pattern.shape[0]
    im = _imager(source, n * pixel, pixel, energy=energy)
    exact = _imager(source, n * pixel, pixel).abbe_image(pattern, pixel)
    image = im.image_from_transmission(pattern, pixel, boundary="periodic")
    peak = max(float(np.max(np.abs(exact))), 1e-12)
    rms = max(float(np.sqrt(np.mean(exact ** 2))), 1e-12)
    return (float(np.max(np.abs(image - exact))) / peak,
            float(np.sqrt(np.mean((image - exact) ** 2))) / rms,
            im.kernels(pixel).n)


def check_kernel_truncation(n: int = 96, pixel: float = 8.0) -> tuple[bool, str, str]:
    """What each quality tier leaves on the table: SOCS keeps `energy` of the eigenvalue sum and drops the rest.

    This is the error the README quotes for "kernel truncation", and it is a *different* error from the real-space
    kernel support measured by the coherent-edge and margin checks: here the field is exact and the sum is short."""
    rows: list[tuple[str, ...]] = []
    worst = (0.0, "")
    curves: dict[tuple[str, str], list[float]] = {}
    for pname, pattern in _truncation_patterns(n, pixel).items():
        for sname, source in SOURCES:
            for tier, energy in TIERS:
                high, rms, kernels = truncation_error(pattern, pixel, source, energy)
                rows.append((pname, sname, tier, f"{energy:.2f}", str(kernels), f"{high:.2e}", f"{rms:.2e}"))
                curves.setdefault((pname, sname), []).append(high)
                if high > worst[0]:
                    worst = (high, f"{tier}/{sname}, {pname}")
    # Keeping more of the sum may not help much, but it must not hurt: a curve that rises means the kernels are not
    # ordered by eigenvalue, which would be a real defect rather than a coarse tier.
    monotone = all(all(b <= a * 1.1 + 1e-12 for a, b in zip(curve, curve[1:], strict=False))
                   for curve in curves.values())
    high_energy = max(curves[(p, s)][-1] for p, s in curves)
    ok = worst[0] < 3e-2 and monotone
    detail = (f"worst {worst[0]:.1e} ({worst[1]}), high tier {high_energy:.1e}"
              + ("" if monotone else "; NOT monotone in energy"))
    header = ("pattern", "source", "tier", "energy", "kernels", "max |dI|", "rms |dI|")
    return ok, detail, _table(header, rows)


# ======================================================================================
# 11. how much field the periodic preview needs
# ======================================================================================
def _aerial(polys: Sequence, grid: Grid, pixel: float, kernel_nm: float, energy: float,
            boundary: str) -> np.ndarray:
    t = transmission_from_polygons(polys, grid, "clear_field", supersample=4)
    im = Imager(wavelength=LAMBDA, na=NA, source=Source.annular(0.6, 0.8), kernel_nm=kernel_nm, energy=energy)
    return im.image_from_transmission(t, pixel, boundary=boundary)


def padded_reference(polys: Sequence, bbox: Sequence[float], pixel: float, margin: float,
                     kernel_nm: float) -> tuple[np.ndarray, Grid]:
    """The unwrapped image of `polys` on a field `margin` wide either side: what the periodic preview approximates.

    `margin` is snapped down to a whole pixel, so this grid and the candidates compared against it share one lattice
    and the comparison is a crop rather than a resample."""
    grid = Grid.from_bbox(bbox, pixel, pixel * math.floor(margin / pixel + 1e-9))
    return _aerial(polys, grid, pixel, kernel_nm, 0.99, "padded"), grid


def _layout_window(image: np.ndarray, grid: Grid, bbox: Sequence[float], pixel: float) -> np.ndarray:
    """The part of `image` covering `bbox`. Every candidate margin is a whole number of pixels, so the grids share a
    lattice and this is a crop rather than a resample."""
    i0 = int(round((bbox[0] - grid.x0) / pixel))
    i1 = int(round((bbox[2] - grid.x0) / pixel))
    j0 = int(round((bbox[1] - grid.y0) / pixel))
    j1 = int(round((bbox[3] - grid.y0) / pixel))
    return image[j0:j1, i0:i1]


def folding_error(polys: Sequence, bbox: Sequence[float], pixel: float, margin: float,
                  reference: tuple[np.ndarray, Grid], kernel_nm: float, energy: float = 0.99) -> float:
    """How much the periodic wrap changes the image over the layout, against a padded reference.

    `margin` is snapped down to a whole pixel so the candidate and the reference share a pixel lattice."""
    snapped = pixel * math.floor(margin / pixel + 1e-9)
    grid = Grid.from_bbox(bbox, pixel, snapped)
    image = _aerial(polys, grid, pixel, kernel_nm, energy, "periodic")
    window = _layout_window(image, grid, bbox, pixel)
    ref_image, ref_grid = reference
    ref = _layout_window(ref_image, ref_grid, bbox, pixel)
    peak = max(float(np.max(np.abs(ref))), 1e-12)
    return float(np.max(np.abs(window - ref))) / peak


def check_margin_adequacy(pixel: float = 8.0) -> tuple[bool, str, str]:
    """The preview wraps its field periodically, so the mask comes back as its own neighbour at one field's distance.

    How wide the field has to be before that ghost stops reaching the layout -- measured on one 193 nm / NA 1.35
    example (three 90 nm lines, 690x600 nm bbox), with the rule's floor and the 480 nm margin most node presets
    carry. This is an example, not a survey of every node: old nodes with much larger kernels get a larger margin
    from `margin_for` (tests/test_presets.py checks every node x case through `model_for`). The reference is the
    same layout imaged with a padded boundary on a field four times the widest candidate. `field` is the shorter
    field side (layout shorter side + 2 margins): the axis the rule has to bring to a kernel domain first."""
    kernel_nm = 8.0 * LAMBDA / NA                      # the optical interaction range the field has to hold
    polys = [rectangle(x - 45.0, -300.0, x + 45.0, 300.0) for x in (-300.0, 0.0, 300.0)]
    bbox = bbox_of(polys)
    extent = layout_extent(polys)                      # the shorter bounding-box side: what the margin rule follows

    ref_margin = 1000.0
    reference = padded_reference(polys, bbox, pixel, ref_margin, kernel_nm)
    floor = Recipe(Optics(), pixel, 0.0).margin_for(extent)        # what the rule falls back to
    preset = Recipe(Optics(), pixel, 480.0).margin_for(extent)     # what a node actually hands the engine
    notes = {round(floor, 6): "margin_for floor", round(preset, 6): "preset margin 480", ref_margin: "reference"}

    rows: list[tuple[str, ...]] = []
    measured: dict[str, float] = {}
    for margin in sorted({0.0, 64.0, 128.0, floor, preset, ref_margin}):
        err = folding_error(polys, bbox, pixel, margin, reference, kernel_nm)
        field = extent + 2.0 * pixel * math.floor(margin / pixel + 1e-9)
        note = notes.get(round(margin, 6), "")
        rows.append((f"{margin:.0f}", f"{field:.0f}", f"{field / kernel_nm:.2f}", f"{err:.2e}", note))
        measured[note or f"{margin:.0f}"] = err
    preset_err, floor_err = measured["preset margin 480"], measured["margin_for floor"]
    ok = preset_err < 1e-2 and floor_err < 1e-2
    detail = (f"193 nm / NA 1.35 example: preset {preset:.0f} nm (field {extent + 2 * preset:.0f} nm = "
              f"{(extent + 2 * preset) / kernel_nm:.2f} kernel domains) leaves {preset_err:.1e}; the rule's floor "
              f"{floor:.0f} nm leaves {floor_err:.1e}")
    header = ("margin", "short field", "field/kernel", "max |dI|", "note")
    return ok, detail, _table(header, rows)



# ======================================================================================
# 12. defocus sign
# ======================================================================================
def _phase_mask(n: int, kind: str) -> np.ndarray:
    """1-D structures along x, replicated over y: binary, 6 % attPSM, alternating PSM, or a 90-degree phase line."""
    x = np.arange(n)
    lo, hi = n // 2 - n // 8, n // 2 + n // 8
    if kind == "binary":
        values = np.where((x >= lo) & (x < hi), 0.0, 1.0)
    elif kind == "att6":
        values = np.where((x >= lo) & (x < hi), -math.sqrt(0.06), 1.0)
    elif kind == "alt":
        values = np.where((x // 12) % 2 == 0, 1.0, -1.0)
    elif kind == "quad":
        values = np.where((x >= lo) & (x < hi), 1j, 1.0)
    else:
        raise ValueError(f"unknown mask kind {kind!r}")
    return np.tile(values, (n, 1)).astype(complex)


def defocus_asymmetry(mask: np.ndarray, pixel: float, defocus_nm: float, source: Source) -> float:
    """max |I(+z) - I(-z)| over the field at full SOCS rank."""
    n = mask.shape[0]
    plus = _imager(source, n * pixel, pixel, defocus_nm=defocus_nm).image_from_transmission(
        mask, pixel, boundary="periodic")
    minus = _imager(source, n * pixel, pixel, defocus_nm=-defocus_nm).image_from_transmission(
        mask, pixel, boundary="periodic")
    return float(np.max(np.abs(plus - minus)))


def check_defocus_symmetry() -> tuple[bool, str, str]:
    """Which masks can see the sign of defocus at all: I(-z) = I(+z; t*) is an identity, so a mask whose transmission
    is *real* -- binary, 6 % attPSM (-0.245 is real!), alternating PSM -- is exactly symmetric in z and no
    0/180-degree phase-shifting mask can ever reveal the sign. A transmission that is neither 0 nor 180 degrees
    (complex, t != t*) is the only kind that breaks the symmetry."""
    n, pixel, z = 96, 8.0, 60.0
    source = Source.annular(0.6, 0.8)
    rows: list[tuple[str, ...]] = []
    real_worst = 0.0
    for kind, name in (("binary", "binary line"), ("att6", "6 % attPSM line"), ("alt", "alternating PSM")):
        value = defocus_asymmetry(_phase_mask(n, kind), pixel, z, source)
        real_worst = max(real_worst, value)
        rows.append((name, "real (0/180 deg)", f"{value:.2e}"))
    quad = defocus_asymmetry(_phase_mask(n, "quad"), pixel, z, source)
    rows.append(("90 deg phase line", "complex", f"{quad:.2e}"))
    ok = real_worst < 1e-12 and quad > 1e-2
    detail = (f"real 0/180 deg masks are symmetric (worst {real_worst:.1e}); a 90 deg phase breaks it "
              f"({quad:.1e} at z = {z:g} nm)")
    return ok, detail, _table(("mask", "transmission", "max|I(+z)-I(-z)|"), rows)


def fresnel_image(mask: np.ndarray, pixel: float, na: float, defocus_nm: float) -> np.ndarray:
    """Independent paraxial angular-spectrum propagation of `mask` by +z, the field travelling toward +z:
    H(f) = exp(-i pi lambda z f^2) inside the NA stop. No pupil, no SOCS, no Abbe sum -- a different formula and a
    different code path, which is what makes it a reference for the *sign*."""
    n = mask.shape[0]
    f = np.fft.fftfreq(n, d=pixel)
    fx, fy = np.meshgrid(f, f)
    inside = np.hypot(fx, fy) <= na / LAMBDA
    phase = np.exp(-1j * math.pi * LAMBDA * defocus_nm * (fx ** 2 + fy ** 2))
    return np.abs(np.fft.ifft2(np.fft.fft2(mask) * np.where(inside, phase, 0.0))) ** 2


def check_defocus_sign() -> tuple[bool, str]:
    """The sign convention, end to end: z > 0 is the image plane displaced +z along the propagation axis, i.e. the
    ideal field propagated a further z. Only a quadrature-phase mask makes the two signs differ in intensity, so it is
    the probe; the reference is the angular-spectrum propagator, a textbook formula independent of our pupil."""
    n, pixel, na, z = 256, 4.0, 0.3, 60.0
    mask = _phase_mask(n, "quad")
    image = _imager(Source.conventional(0.0), n * pixel, pixel, na=na, defocus_nm=z).image_from_transmission(
        mask, pixel, boundary="periodic")
    forward = fresnel_image(mask, pixel, na, z)
    backward = fresnel_image(mask, pixel, na, -z)
    scale = max(float(np.max(forward)), 1e-12)
    d_plus = float(np.max(np.abs(image - forward))) / scale
    d_minus = float(np.max(np.abs(image - backward))) / scale
    ok = d_plus < 1e-2 and d_minus > 10.0 * d_plus
    return ok, (f"I(+z) vs Fresnel(+z) {d_plus:.1e}; vs Fresnel(-z) {d_minus:.1e} -> z > 0 is propagation along the "
                f"beam (NA {na:g}, z {z:g} nm, 90 deg probe)")


CHECKS: list[tuple[str, Callable[..., tuple[bool, str] | tuple[bool, str, str]]]] = [
    ("clear field images to I = 1", check_clear_field),
    ("SOCS matches brute-force Abbe", check_socs_vs_abbe),
    ("coherent edge matches the analytic profile", check_coherent_edge),
    ("grating modulation vanishes below the cutoff pitch", check_resolution_cutoff),
    ("defocus phase and symmetry", check_defocus),
    ("mirror-symmetric mask gives a mirror-symmetric image", check_mirror_symmetry),
    ("resist diffusion gives an erf profile", check_resist_diffusion),
    ("4x demagnification is scale invariant", check_demagnification),
    ("EPE tracks target translation", check_epe),
    ("quality tiers: what the eigenvalue truncation costs", check_kernel_truncation),
    ("margin: how much field the periodic preview needs", check_margin_adequacy),
    ("defocus symmetry: only a complex mask breaks it", check_defocus_symmetry),
    ("defocus sign matches Fresnel propagation", check_defocus_sign),
]


def run() -> list[Result]:
    out = []
    for name, fn in CHECKS:
        t0 = time.perf_counter()
        produced = fn()
        table = cast(tuple[bool, str, str], produced)[2] if len(produced) > 2 else ""
        out.append(Result(name, produced[0], produced[1], time.perf_counter() - t0, table))
    return out


def main() -> int:
    results = run()
    for r in results:
        print(f"[{'ok' if r.ok else 'FAIL'}] {r.name:<52} {r.detail}  ({r.seconds:.1f} s)")
        for line in r.table.splitlines():
            print(f"      {line}")
    bad = [r.name for r in results if not r.ok]
    print(f"{len(results) - len(bad)}/{len(results)} checks passed" + (f"; failed: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0
