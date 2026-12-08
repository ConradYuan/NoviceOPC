"""Physics self-checks: ``noviceopc selftest``.

Every check compares the imaging / resist / EPE code against an independent reference (analytic formula, brute-force
Abbe summation, symmetry or scale invariance). A failure means the kernel cannot be trusted, not merely that a number
drifted.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.special import erf

from ..kernel.geometry import rectangle
from ..kernel.opc.common import ProcessModel, measure_epe
from ..kernel.optics import Imager, Source, pupil
from ..kernel.resist import ConstantThreshold, convolve_kernel

LAMBDA = 193.0
NA = 1.35


@dataclass
class Result:
    name: str
    ok: bool
    detail: str
    seconds: float


def _imager(source: Source, kernel_nm: float, pixel: float, **kw) -> Imager:
    nk = int(round(kernel_nm / pixel))
    return Imager(wavelength=LAMBDA, na=NA, source=source, kernel_nm=nk * pixel, energy=1.0, max_kernels=100000, **kw)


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


CHECKS: list[tuple[str, Callable[[], tuple[bool, str]]]] = [
    ("clear field images to I = 1", check_clear_field),
    ("SOCS matches brute-force Abbe", check_socs_vs_abbe),
    ("coherent edge matches the analytic profile", check_coherent_edge),
    ("grating modulation vanishes below the cutoff pitch", check_resolution_cutoff),
    ("defocus phase and symmetry", check_defocus),
    ("mirror-symmetric mask gives a mirror-symmetric image", check_mirror_symmetry),
    ("resist diffusion gives an erf profile", check_resist_diffusion),
    ("4x demagnification is scale invariant", check_demagnification),
    ("EPE tracks target translation", check_epe),
]


def run() -> list[Result]:
    out = []
    for name, fn in CHECKS:
        t0 = time.perf_counter()
        ok, detail = fn()
        out.append(Result(name, ok, detail, time.perf_counter() - t0))
    return out


def main() -> int:
    results = run()
    for r in results:
        print(f"[{'ok' if r.ok else 'FAIL'}] {r.name:<52} {r.detail}  ({r.seconds:.1f} s)")
    bad = [r.name for r in results if not r.ok]
    print(f"{len(results) - len(bad)}/{len(results)} checks passed" + (f"; failed: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0
