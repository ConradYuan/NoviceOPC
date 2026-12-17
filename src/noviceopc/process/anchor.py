"""Anchoring the resist threshold on an isolated feature, on a field large enough for the kernel.

`ProcessModel.anchored` fixes the anchor field at 2 um square. That is narrower than the SOCS kernel domain of an i-line
or g-line scanner (8 lambda / NA is 5-10 um there), so the kernel folds back onto the anchor feature and the threshold
comes out wrong -- 0.2578 instead of 0.2724 for a 250 nm KrF line. Here the field is sized to the kernel instead: one
kernel domain tall, so the line ends sit outside the kernel support, and one kernel domain plus the feature wide, so the
feature is isolated. Making it bigger does not move the threshold, it only costs time."""
from __future__ import annotations

import math

from ..kernel.geometry import rectangle
from ..kernel.opc.common import ProcessModel, value_at
from ..kernel.optics import Grid, Imager
from ..kernel.resist import ConstantThreshold


def _fft_friendly(n: int) -> int:
    """Smallest m >= n with no prime factor above 7: pocketfft is several times slower on sizes with a larger prime
    factor, and the anchor field is only a floor, so rounding up costs nothing but a slightly larger field."""
    while True:
        m = n
        for p in (2, 3, 5, 7):
            while m % p == 0:
                m //= p
        if m == 1:
            return n
        n += 1


def anchor_threshold(imager: Imager, cd: float, tone: str = "clear_field", shape: str = "line",
                     pixel: float = 8.0) -> float:
    """The constant threshold at which an ISOLATED `cd`-wide line (shape='line') or `cd` x `cd` hole (shape='hole')
    prints at its drawn size.

    Pass an imager at nominal focus (defocus_nm=0), as `Recipe.threshold` does: the threshold describes the resist, so
    a defocused imager here would fold the focus into a number that is supposed to be independent of it."""
    kernel_nm = imager.kernel_nm or 8.0 * imager.wavelength / imager.na
    pad = 2 * (max(8, int(round(kernel_nm / pixel))) // 2)        # the anchor image is taken with the padded boundary
    width = cd + kernel_nm
    height = kernel_nm if shape == "line" else width
    nx = _fft_friendly(int(math.ceil(width / pixel)) + pad) - pad
    ny = _fft_friendly(int(math.ceil(height / pixel)) + pad) - pad
    grid = Grid(-nx * pixel / 2, -ny * pixel / 2, nx, ny, pixel)
    half = ny * pixel / 2 if shape == "line" else cd / 2
    image = imager.image([rectangle(-cd / 2, -half, cd / 2, half)], grid, tone=tone)
    return float(value_at(image, grid, cd / 2, 0.0))


def anchored_model(imager: Imager, cd: float, tone: str = "clear_field", shape: str = "line", pixel: float = 8.0,
                   margin: float = 480.0) -> ProcessModel:
    """Constant-threshold process model whose threshold is :func:`anchor_threshold`."""
    return ProcessModel(imager, ConstantThreshold(anchor_threshold(imager, cd, tone, shape, pixel)), tone, pixel,
                        margin)


def resist_threshold(pm: ProcessModel) -> float:
    """The threshold of a model with a constant-threshold resist, which is what every anchored model has."""
    if not isinstance(pm.resist, ConstantThreshold):
        raise TypeError(f"expected a constant-threshold resist, got {type(pm.resist).__name__}")
    return pm.resist.threshold
