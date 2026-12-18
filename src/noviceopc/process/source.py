"""Illumination sources: the kernel's four shapes plus extended ones (c-quad, multipole, five-pole, Gaussian,
elliptical and freeform pixels).

Qt-free. `Source` subclasses the vendored kernel's dataclass, so an `Imager` accepts it wherever a kernel `Source` is
expected: the kernel only calls `source(sx, sy)`, reads `sigma_max` and keys its cache on `repr(source)`. The kernel
kinds still delegate to the kernel implementation, so their numbers are unchanged; the extended kinds live only here.

Source coordinates are in sigma units (spatial frequency / (NA / wavelength)): the pupil edge is the unit circle and
1 nm there is the same as 1 nm in the kernel's own source sampling."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..kernel.optics import Source as KernelSource

KINDS = ("conventional", "annular", "dipole", "quasar", "cquad", "pentapole", "multipole", "gaussian",
         "elliptical", "pixel")
KERNEL_KINDS = ("conventional", "annular", "dipole", "quasar")
PIXEL_N = 11
PIXEL_N_MIN = 3
PIXEL_N_MAX = 129
EXPORT_GRID = 41               # grid an analytic source is sampled on when it is written to a source map
PIXEL_RADIUS = 0.65            # radius of the disk the default pixel grid starts from

# Which form fields define each kind, and the defaults a kind brings when it is picked. Keeping the visibility data
# here (Qt-free) means the form and any future front end agree on what a shape actually reads.
KIND_FIELDS: dict[str, tuple[str, ...]] = {
    "conventional": ("sigma",),
    "annular": ("sigma_in", "sigma_out"),
    "dipole": ("sigma_in", "sigma_out", "opening_deg", "orientation"),
    "quasar": ("sigma_in", "sigma_out", "opening_deg", "rotate_deg"),
    "cquad": ("sigma_in", "sigma_out", "opening_deg", "rotate_deg"),
    "pentapole": ("sigma_in", "sigma_out", "opening_deg", "rotate_deg", "center_sigma"),
    "multipole": ("sigma_in", "sigma_out", "opening_deg", "poles", "rotate_deg", "center_sigma"),
    "gaussian": ("sigma",),
    "elliptical": ("sigma_in", "sigma_out", "aspect", "rotate_deg"),
    "pixel": (),
}
KIND_DEFAULTS: dict[str, dict[str, float | int]] = {
    "quasar": {"rotate_deg": 45.0},
    "cquad": {"rotate_deg": 0.0},
    "pentapole": {"rotate_deg": 45.0, "center_sigma": 0.3},
    "multipole": {"rotate_deg": 0.0, "poles": 4, "center_sigma": 0.0},
    "elliptical": {"rotate_deg": 0.0, "aspect": 0.6},
    "gaussian": {"sigma": 0.25},
}


def pixel_n_of(pixels: tuple[float, ...] | list[float]) -> int:
    """Side of the square pixel grid a flat row-major list represents, or 0 when it is not square."""
    if not pixels:
        return 0
    n = int(round(math.sqrt(len(pixels))))
    return n if n * n == len(pixels) and n >= 2 else 0


def resample_pixels(pixels: tuple[float, ...] | list[float], n: int, *, mask_outside: bool = True) -> tuple[float, ...]:
    """Bilinearly resample a pixel source to an `n x n` grid (row 0 = lowest sy).

    Used when the pixel grid size is changed or a map with another resolution is loaded. Cells whose centres fall
    outside the pupil circle are zeroed, the same rule the kernel uses when it samples a pixel source."""
    n = int(n)
    if n < 2:
        raise ValueError(f"pixel grid must be at least 2x2, got {n}")
    old_n = pixel_n_of(pixels)
    if old_n == 0:
        return default_pixels(n)
    if old_n == n:
        return tuple(float(v) for v in pixels)
    old = np.asarray(pixels, dtype=float).reshape(old_n, old_n)
    axis = (np.arange(n) + 0.5) / n * old_n - 0.5
    floor = np.floor(axis).astype(int)
    frac = axis - floor
    pad = np.pad(old, 1, mode="constant")
    ix0, ix1 = floor + 1, floor + 2
    iy0, iy1 = ix0, ix1
    q00 = pad[np.ix_(iy0, ix0)]
    q01 = pad[np.ix_(iy0, ix1)]
    q10 = pad[np.ix_(iy1, ix0)]
    q11 = pad[np.ix_(iy1, ix1)]
    wx = frac[None, :]
    wy = frac[:, None]
    out = (q00 * (1.0 - wx) + q01 * wx) * (1.0 - wy) + (q10 * (1.0 - wx) + q11 * wx) * wy
    out = np.clip(out, 0.0, 1.0)
    if mask_outside:
        centres = -1.0 + (np.arange(n) + 0.5) * 2.0 / n
        cx, cy = np.meshgrid(centres, centres)
        out = np.where(cx * cx + cy * cy <= 1.0 + 1e-12, out, 0.0)
    return tuple(float(v) for v in out.ravel())


def default_pixels(n: int = PIXEL_N, radius: float = PIXEL_RADIUS) -> tuple[float, ...]:
    """A grid of zeros and ones with a lit disk in the middle, row-major with y increasing.

    It gives a freeform source something sensible to start from: the student erases with the right button and lights
    cells with the left, instead of starting from a blank (which the kernel would read as a single on-axis point)."""
    out: list[float] = []
    for j in range(n):
        cy = -1.0 + (j + 0.5) * 2.0 / n
        for i in range(n):
            cx = -1.0 + (i + 0.5) * 2.0 / n
            out.append(1.0 if math.hypot(cx, cy) <= radius else 0.0)
    return tuple(out)


@dataclass(eq=False)
class Source(KernelSource):
    """An illumination source in sigma units, kernel-compatible and extended.

    Inherited fields keep the kernel's names. `sigma` is the disk radius for `conventional` and the Gaussian width for
    `gaussian`; the ring kinds use `sigma_in`/`sigma_out`; `elliptical` uses them as inner/outer semi-major radii and
    `aspect` as the minor/major ratio. `pixels` is a row-major `PIXEL_N x PIXEL_N` grid for `pixel`."""

    rotate_deg: float = 0.0
    poles: int = 4
    center_sigma: float = 0.0
    aspect: float = 1.0
    pixels: tuple[float, ...] = ()

    @classmethod
    def conventional(cls, sigma: float) -> Source:
        return cls("conventional", sigma=sigma)

    @classmethod
    def annular(cls, sigma_in: float, sigma_out: float) -> Source:
        return cls("annular", sigma_in=sigma_in, sigma_out=sigma_out)

    @classmethod
    def dipole(cls, sigma_in: float, sigma_out: float, opening_deg: float = 30.0, orientation: str = "x") -> Source:
        return cls("dipole", sigma_in=sigma_in, sigma_out=sigma_out, opening_deg=opening_deg, orientation=orientation)

    @classmethod
    def quasar(cls, sigma_in: float, sigma_out: float, opening_deg: float = 30.0,
               rotate_deg: float = 45.0) -> Source:
        return cls("quasar", sigma_in=sigma_in, sigma_out=sigma_out, opening_deg=opening_deg, rotate_deg=rotate_deg)

    @classmethod
    def cquad(cls, sigma_in: float, sigma_out: float, opening_deg: float = 30.0,
              rotate_deg: float = 0.0) -> Source:
        return cls("cquad", sigma_in=sigma_in, sigma_out=sigma_out, opening_deg=opening_deg, rotate_deg=rotate_deg)

    @classmethod
    def pentapole(cls, sigma_in: float, sigma_out: float, opening_deg: float = 30.0, rotate_deg: float = 45.0,
                  center_sigma: float = 0.3) -> Source:
        return cls("pentapole", sigma_in=sigma_in, sigma_out=sigma_out, opening_deg=opening_deg,
                   rotate_deg=rotate_deg, center_sigma=center_sigma)

    @classmethod
    def multipole(cls, sigma_in: float, sigma_out: float, opening_deg: float = 30.0, poles: int = 4,
                  rotate_deg: float = 0.0, center_sigma: float = 0.0) -> Source:
        return cls("multipole", sigma_in=sigma_in, sigma_out=sigma_out, opening_deg=opening_deg, poles=poles,
                   rotate_deg=rotate_deg, center_sigma=center_sigma)

    @classmethod
    def gaussian(cls, sigma: float) -> Source:
        return cls("gaussian", sigma=sigma)

    @classmethod
    def elliptical(cls, sigma_in: float, sigma_out: float, aspect: float = 0.6,
                   rotate_deg: float = 0.0) -> Source:
        return cls("elliptical", sigma_in=sigma_in, sigma_out=sigma_out, aspect=aspect, rotate_deg=rotate_deg)

    @classmethod
    def pixel(cls, pixels: tuple[float, ...] | None = None) -> Source:
        return cls("pixel", pixels=default_pixels() if pixels is None else tuple(float(v) for v in pixels))

    @property
    def pixel_n(self) -> int:
        """Side of the square pixel grid for a `pixel` source (0 for any other kind or a ragged list)."""
        return pixel_n_of(self.pixels)

    # ------------------------------------------------------------------ kernel contract
    @property
    def sigma_max(self) -> float:
        kind = self.kind
        if kind in KERNEL_KINDS:
            return super().sigma_max
        if kind == "gaussian":
            return min(1.0, 3.0 * max(float(self.sigma), 1e-3))
        if kind == "pixel":
            return 1.0
        if kind == "elliptical":
            return max(float(self.sigma_in), float(self.sigma_out)) * max(1.0, float(self.aspect))
        hi = max(float(self.sigma_in), float(self.sigma_out))
        if kind in ("pentapole", "multipole"):
            hi = max(hi, float(self.center_sigma))
        return hi

    def __call__(self, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
        if self.kind in KERNEL_KINDS:
            return super().__call__(sx, sy)
        sx = np.asarray(sx, dtype=float)
        sy = np.asarray(sy, dtype=float)
        if self.kind == "gaussian":
            sigma = max(float(self.sigma), 1e-6)
            r = np.hypot(sx, sy)
            lim = self.sigma_max
            return np.where(r <= lim + 1e-12, np.exp(-0.5 * (r / sigma) ** 2), 0.0)
        if self.kind == "pixel":
            return self._pixel(sx, sy)
        if self.kind == "elliptical":
            return self._elliptical(sx, sy)
        r = np.hypot(sx, sy)
        ring = self._ring(r)
        if self.kind in ("cquad", "quasar", "pentapole", "multipole"):
            poles = 4 if self.kind in ("cquad", "quasar", "pentapole") else max(1, int(self.poles))
            centres = [self.rotate_deg + 360.0 * k / poles for k in range(poles)]
            ok = np.zeros(r.shape, dtype=bool)
            for centre in centres:
                d = (np.degrees(np.arctan2(sy, sx)) - centre + 180.0) % 360.0 - 180.0
                ok |= np.abs(d) <= self.opening_deg / 2.0 + 1e-9
            out = ring & ok
            if self.kind in ("pentapole", "multipole") and self.center_sigma > 0:
                out |= r <= self.center_sigma + 1e-12
            return out.astype(float)
        if self.kind == "annular":
            return ring.astype(float)
        raise ValueError(f"unknown source kind {self.kind!r}")

    def _ring(self, r: np.ndarray) -> np.ndarray:
        lo, hi = sorted((float(self.sigma_in), float(self.sigma_out)))
        return (r >= lo - 1e-12) & (r <= hi + 1e-12)

    def _elliptical(self, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
        theta = math.radians(float(self.rotate_deg))
        c, s = math.cos(theta), math.sin(theta)
        xr = sx * c + sy * s
        yr = -sx * s + sy * c
        aspect = max(float(self.aspect), 1e-3)
        q = np.hypot(xr, yr / aspect)
        return self._ring(q).astype(float)

    def _pixel(self, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
        n = self.pixel_n
        sx, sy = np.broadcast_arrays(sx, sy)
        if n < 2:
            return np.zeros(sx.shape, dtype=float)
        inside = sx * sx + sy * sy <= 1.0 + 1e-12
        ix = np.clip(np.floor((sx + 1.0) * 0.5 * n).astype(int), 0, n - 1)
        iy = np.clip(np.floor((sy + 1.0) * 0.5 * n).astype(int), 0, n - 1)
        grid = np.asarray(self.pixels, dtype=float).reshape(n, n)
        return np.where(inside, grid[iy, ix], 0.0)

    # ------------------------------------------------------------------ identity
    def __eq__(self, other: object) -> bool:
        if isinstance(other, KernelSource):
            return signature(self) == signature(other)
        return NotImplemented

    def __hash__(self) -> int:
        return hash(signature(self))

    def __repr__(self) -> str:
        return (f"Source(kind={self.kind!r}, sigma={self.sigma!r}, sigma_in={self.sigma_in!r}, "
                f"sigma_out={self.sigma_out!r}, opening_deg={self.opening_deg!r}, orientation={self.orientation!r}, "
                f"rotate_deg={self.rotate_deg!r}, poles={self.poles!r}, center_sigma={self.center_sigma!r}, "
                f"aspect={self.aspect!r}, pixels={self.pixels!r})")


def as_source(source: KernelSource) -> Source:
    """The extended view of any kernel source; an extended source comes back unchanged."""
    if isinstance(source, Source):
        return source
    return Source(kind=source.kind, sigma=source.sigma, sigma_in=source.sigma_in, sigma_out=source.sigma_out,
                  opening_deg=source.opening_deg, orientation=source.orientation, rotate_deg=source.rotate_deg)


def signature(source: KernelSource) -> tuple:
    """What actually defines the shape, for equality and hashing. Fields a kind ignores are left out, so an extended
    `annular` equals the kernel one and `node_matching` still recognises a node after a round trip through the form."""
    kind = source.kind
    if kind == "conventional":
        return ("conventional", float(source.sigma))
    if kind == "annular":
        return ("annular", float(source.sigma_in), float(source.sigma_out))
    if kind == "dipole":
        return ("dipole", float(source.sigma_in), float(source.sigma_out), float(source.opening_deg),
                str(source.orientation))
    if kind == "quasar":
        return ("quasar", float(source.sigma_in), float(source.sigma_out), float(source.opening_deg),
                float(source.rotate_deg) % 360.0)
    if kind == "cquad":
        return ("cquad", float(source.sigma_in), float(source.sigma_out), float(source.opening_deg),
                float(source.rotate_deg) % 360.0)
    if kind == "pentapole":
        return ("pentapole", float(source.sigma_in), float(source.sigma_out), float(source.opening_deg),
                float(source.rotate_deg) % 360.0, float(getattr(source, "center_sigma", 0.0)))
    if kind == "multipole":
        return ("multipole", float(source.sigma_in), float(source.sigma_out), float(source.opening_deg),
                int(getattr(source, "poles", 4)), float(source.rotate_deg) % 360.0,
                float(getattr(source, "center_sigma", 0.0)))
    if kind == "gaussian":
        return ("gaussian", float(source.sigma))
    if kind == "elliptical":
        return ("elliptical", float(source.sigma_in), float(source.sigma_out),
                float(getattr(source, "aspect", 1.0)), float(source.rotate_deg) % 360.0)
    if kind == "pixel":
        return ("pixel", tuple(round(float(v), 6) for v in getattr(source, "pixels", ())))
    return (kind, repr(source))


_SPEC_ALIASES = {"opening": "opening_deg", "rotate": "rotate_deg", "center": "center_sigma"}


def parse_spec(text: str) -> Source:
    """``kind[:key=value,...]`` -> Source, for the command line.

    Raises ValueError with the available names rather than letting a typo silently change nothing."""
    head, _, tail = text.partition(":")
    kind = head.strip().lower()
    if kind not in KINDS:
        raise ValueError(f"unknown source kind {kind!r}; have {', '.join(KINDS)}")
    values: dict[str, object] = dict(KIND_DEFAULTS.get(kind, {}))
    tail = tail.strip()
    if kind == "pixel":
        if tail:
            raise ValueError("pixel takes no parameters here; it is painted in the GUI")
        return Source.pixel()
    if tail:
        fields = KIND_FIELDS[kind]
        for item in tail.split(","):
            key, sep, value = item.partition("=")
            if not sep:
                raise ValueError(f"bad source option {item.strip()!r}; expected key=value")
            key = key.strip().lower()
            key = _SPEC_ALIASES.get(key, key)
            if key not in fields:
                raise ValueError(f"{kind} does not read {key!r}; it reads {', '.join(fields)}")
            values[key] = _spec_value(key, value.strip())
    source = Source(kind=kind, **values)           # type: ignore[arg-type]
    if kind in ("annular", "dipole", "quasar", "cquad", "pentapole", "multipole", "elliptical") \
            and source.sigma_in >= source.sigma_out:
        raise ValueError(f"sigma_in ({source.sigma_in:g}) must be smaller than sigma_out ({source.sigma_out:g})")
    return source


def _spec_value(key: str, text: str) -> object:
    if key == "orientation":
        if text not in ("x", "y"):
            raise ValueError(f"orientation must be x or y, not {text!r}")
        return text
    if key == "poles":
        try:
            poles = int(text)
        except ValueError as exc:
            raise ValueError(f"poles must be an integer, not {text!r}") from exc
        if not 2 <= poles <= 16:
            raise ValueError(f"poles must be between 2 and 16, not {poles}")
        return poles
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"bad number for {key}: {text!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"bad number for {key}: {text!r}")
    if key in ("sigma", "sigma_in", "sigma_out", "center_sigma") and not 0.0 <= value <= 1.0:
        raise ValueError(f"{key} must be between 0 and 1, not {value:g}")
    if key == "opening_deg" and not 1.0 <= value <= 360.0:
        raise ValueError(f"opening must be between 1 and 360 degrees, not {value:g}")
    if key == "aspect" and not 0.05 <= value <= 1.0:
        raise ValueError(f"aspect must be between 0.05 and 1, not {value:g}")
    return value


def source_text(source: KernelSource) -> str:
    """One-line description for reports and the command line; the four kernel kinds keep their old wording."""
    kind = source.kind
    if kind == "conventional":
        return f"conventional sigma {source.sigma:g}"
    if kind in ("annular", "dipole", "quasar"):
        return f"{kind} sigma {source.sigma_in:g}-{source.sigma_out:g}"
    if kind == "gaussian":
        return f"gaussian sigma {source.sigma:g}"
    if kind == "elliptical":
        aspect = float(getattr(source, "aspect", 1.0))
        rotate = float(getattr(source, "rotate_deg", 0.0))
        return f"elliptical sigma {source.sigma_in:g}-{source.sigma_out:g} aspect {aspect:g} rotate {rotate:g}"
    if kind == "pixel":
        pixels = getattr(source, "pixels", ())
        n = pixel_n_of(pixels)
        lit = sum(1 for v in pixels if v > 0)
        return f"pixel {n}x{n} ({lit} lit)"
    poles = int(getattr(source, "poles", 4))
    center = float(getattr(source, "center_sigma", 0.0))
    head = f"multipole({poles})" if kind == "multipole" else kind
    tail = f" center {center:g}" if center > 0 else ""
    return (f"{head} sigma {source.sigma_in:g}-{source.sigma_out:g} opening {source.opening_deg:g} "
            f"rotate {source.rotate_deg:g}{tail}")
