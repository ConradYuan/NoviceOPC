"""Vendored LithoMask kernel (MIT License, see LICENSE-LITHOMASK).

Source    https://github.com/AtharvSagare/LithoMask
Release   v1.0.0 (2026-11-17)
Commit    e4ca87d2df126f7de57d51f43bfc465724fab491
Files     geometry.py, optics.py, resist.py, layout.py, opc/

Local modifications
  optics.py  Kernels.clear_field_response() added; Imager.image_from_transmission() now divides the intensity by it.
             The real-space kernels are truncated to the kernel domain, so on a grid smaller than that domain their DC
             gain drops below 1 and a clear mask no longer images to I = 1 (2-3 % off at 193 nm / NA 1.35). Dividing by
             the clear-field response of the same kernels restores TCC(0,0) = 1 for every grid size and costs no extra
             FFT. Nothing else in the vendored tree was changed.
"""
