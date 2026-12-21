"""Readout model: how fast a focal plane can be read, and so the fastest frame rate (Wyrmsight Chapter 4, E2).

A frame is read out pixel by pixel through a few parallel outputs, each clocked at the pixel clock, so reading the rows
in use takes

    t_read = rows_read * columns / (outputs * f_pixel)

(no row or frame overhead; a lower bound on real readout circuits). Reading fewer rows (a window) reads faster and
narrows the field of view in the same proportion. Two timing modes (Holst, *Electro-Optical Imaging System
Performance*; any ROIC data sheet):

- integrate-then-read (``itr``): the pixel integrates, then is read, so the frame period is at least
  ``t_int + t_read``; at a given frame rate the integration can last at most ``1/f - t_read``;
- integrate-while-read (``iwr``): the next frame integrates while the last is read, so the period is at least the
  longer of the two; the integration can last the whole frame period.

In both modes no frame can be shorter than its readout, so the frame rate is at most ``1 / t_read``. With ``mode``
``off`` nothing is limited, which keeps every existing result as it was. A trade-study rule, not a circuit model.
"""
from __future__ import annotations

MODES = ("off", "itr", "iwr")


def readout_time_s(rows_read: int, columns: int, outputs: int, pixel_clock_mhz: float) -> float:
    """Time to read ``rows_read`` rows of ``columns`` pixels through ``outputs`` outputs at ``pixel_clock_mhz``."""
    if rows_read < 1 or columns < 1 or outputs < 1 or pixel_clock_mhz <= 0:
        raise ValueError("rows, columns and outputs must be at least 1 and the pixel clock positive")
    return rows_read * columns / (outputs * pixel_clock_mhz * 1e6)


def max_frame_rate_hz(t_read_s: float, mode: str, t_int_s: float = 0.0) -> float:
    """Fastest frame rate for a readout time and (optionally) an integration time."""
    if mode not in MODES:
        raise ValueError(f"readout mode must be one of {MODES}")
    if mode == "off":
        return float("inf")
    period = t_int_s + t_read_s if mode == "itr" else max(t_int_s, t_read_s)
    return 1.0 / period


def integration_cap_s(frame_rate_hz: float, t_read_s: float, mode: str) -> float:
    """Longest integration a frame allows: the frame period, less the readout when the two cannot overlap."""
    period = 1.0 / frame_rate_hz
    if mode == "itr":
        return max(period - t_read_s, 0.0)
    return period


def apply(frame_rate_hz: float, rows: int, columns: int, mode: str, outputs: int, pixel_clock_mhz: float,
          window_rows: int = 0) -> dict:
    """The frame rate the focal plane can actually run, the rows read, the readout time and the integration cap.

    ``window_rows`` 0 reads the whole frame; otherwise only that many rows (at most ``rows``) are read and used."""
    if window_rows < 0 or window_rows > rows:
        raise ValueError("window_rows must be 0 (the whole frame) or between 1 and the format's rows")
    used = window_rows or rows
    if mode == "off":
        return dict(mode=mode, rows_used=used, t_read_s=0.0, max_frame_rate_hz=float("inf"), frame_rate_hz=frame_rate_hz,
                    clamped=False, t_int_cap_s=1.0 / frame_rate_hz)
    t_read = readout_time_s(used, columns, outputs, pixel_clock_mhz)
    f_max = max_frame_rate_hz(t_read, mode)
    f = min(frame_rate_hz, f_max)
    return dict(mode=mode, rows_used=used, t_read_s=t_read, max_frame_rate_hz=f_max, frame_rate_hz=f,
                clamped=bool(frame_rate_hz > f_max * (1 + 1e-12)), t_int_cap_s=integration_cap_s(f, t_read, mode))
