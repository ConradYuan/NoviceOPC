import numpy as np

from noviceopc.kernel.optics import Imager, Source


def test_clear_field_is_one_on_a_grid_smaller_than_the_kernel_domain():
    """Regression: the real-space kernels are cropped to a 256 px grid here, which used to drop the clear-field
    response to 0.98 before Imager.image_from_transmission() was normalised by Kernels.clear_field_response()."""
    im = Imager(wavelength=193.0, na=1.35, source=Source.annular(0.6, 0.8), energy=0.95)
    assert im.kernels(4.0).nk > 256
    img = im.image_from_transmission(np.ones((256, 256), dtype=complex), 4.0, boundary="periodic")
    assert np.max(np.abs(img - 1.0)) < 1e-12
