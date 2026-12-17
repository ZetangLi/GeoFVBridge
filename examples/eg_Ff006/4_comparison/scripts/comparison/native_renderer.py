#!/usr/bin/env python3
"""Dependency-free Windows renderer for the FluidFlower comparison charts."""

from __future__ import annotations

import ctypes
import argparse
import json
import math
import struct
import zlib
from ctypes import wintypes
from pathlib import Path


SVG_WIDTH = 792.0
SVG_HEIGHT = 576.0
X_MIN = 0.0
X_MAX = 120.0


def _co2_text_runs(value: str) -> list[tuple[str, float, float]]:
    """Split CO2 into positioned runs: text, font scale, downward em shift."""
    value = str(value)
    runs: list[tuple[str, float, float]] = []
    cursor = 0
    while True:
        index = value.find("CO2", cursor)
        if index < 0:
            if cursor < len(value):
                runs.append((value[cursor:], 1.0, 0.0))
            break
        if index > cursor:
            runs.append((value[cursor:index], 1.0, 0.0))
        runs.append(("CO", 1.0, 0.0))
        runs.append(("2", 0.70, 0.18))
        cursor = index + 3
    return runs or [("", 1.0, 0.0)]


def _nice_axis_upper(value: float) -> tuple[float, list[float]]:
    if value <= 0:
        return 1.0, [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]
    raw_step = value / 5.0
    exponent = math.floor(math.log10(raw_step))
    fraction = raw_step / (10.0 ** exponent)
    if fraction <= 1.0:
        nice_fraction = 1.0
    elif fraction <= 2.0:
        nice_fraction = 2.0
    elif fraction <= 2.5:
        nice_fraction = 2.5
    elif fraction <= 5.0:
        nice_fraction = 5.0
    else:
        nice_fraction = 10.0
    step = nice_fraction * (10.0 ** exponent)
    upper = math.ceil(value / step - 1.0e-12) * step
    count = int(round(upper / step))
    return upper, [index * step for index in range(count + 1)]


def _tick_label(value: float, step: float) -> str:
    if step >= 1.0 and math.isclose(step, round(step), rel_tol=1.0e-12):
        return str(int(round(value)))
    decimals = max(0, min(4, -math.floor(math.log10(step)) + 1))
    return f"{value:.{decimals}f}".rstrip("0").rstrip(".")


def _layout(plot: dict) -> dict:
    left = 105.0
    right = 26.0
    bottom = 486.0
    entries = [plot["user"]] + plot["references"]
    legend_columns = int(plot["legend_columns"])
    legend_rows = math.ceil(len(entries) / legend_columns)
    legend_first_y = 53.0
    legend_row_gap = 20.0
    top = legend_first_y + (legend_rows - 1) * legend_row_gap + 27.0
    plot_width = SVG_WIDTH - left - right
    plot_height = bottom - top
    all_values = [mass for series in entries for _, mass in series["points"]]
    y_upper, y_ticks = _nice_axis_upper(max(all_values))
    return {
        "left": left,
        "right": right,
        "top": top,
        "bottom": bottom,
        "plot_width": plot_width,
        "plot_height": plot_height,
        "entries": entries,
        "legend_columns": legend_columns,
        "legend_first_y": legend_first_y,
        "legend_row_gap": legend_row_gap,
        "y_upper": y_upper,
        "y_ticks": y_ticks,
        "y_step": y_ticks[1] - y_ticks[0] if len(y_ticks) > 1 else y_upper,
    }


def _hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[index : index + 2], 16) for index in (0, 2, 4))


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _RGBQUAD(ctypes.Structure):
    _fields_ = [
        ("rgbBlue", ctypes.c_ubyte),
        ("rgbGreen", ctypes.c_ubyte),
        ("rgbRed", ctypes.c_ubyte),
        ("rgbReserved", ctypes.c_ubyte),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", _RGBQUAD * 1)]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


def _colorref(value: str) -> int:
    red, green, blue = _hex_rgb(value)
    return red | (green << 8) | (blue << 16)


def _write_native_png(plot: dict, style: dict, path: Path) -> None:
    if not hasattr(ctypes, "windll"):
        raise RuntimeError("The native PNG renderer requires Windows GDI.")

    width = round(float(style["width_in"]) * int(style["dpi"]))
    height = round(float(style["height_in"]) * int(style["dpi"]))
    scale_x = width / SVG_WIDTH
    scale_y = height / SVG_HEIGHT
    layout = _layout(plot)
    gdi = ctypes.windll.gdi32
    user = ctypes.windll.user32

    handle = ctypes.c_void_p
    gdi.CreateCompatibleDC.argtypes = [handle]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateDIBSection.argtypes = [
        handle,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        handle,
        wintypes.DWORD,
    ]
    gdi.CreateDIBSection.restype = wintypes.HBITMAP
    gdi.SelectObject.argtypes = [handle, handle]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi.CreatePen.restype = wintypes.HGDIOBJ
    gdi.CreateFontW.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        wintypes.LPCWSTR,
    ]
    gdi.CreateFontW.restype = wintypes.HGDIOBJ
    gdi.GetStockObject.argtypes = [ctypes.c_int]
    gdi.GetStockObject.restype = wintypes.HGDIOBJ
    gdi.DeleteObject.argtypes = [handle]
    gdi.DeleteDC.argtypes = [handle]
    gdi.SetBkMode.argtypes = [handle, ctypes.c_int]
    gdi.SetTextColor.argtypes = [handle, wintypes.DWORD]
    gdi.MoveToEx.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi.LineTo.argtypes = [handle, ctypes.c_int, ctypes.c_int]
    gdi.Rectangle.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    gdi.Ellipse.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    gdi.SaveDC.argtypes = [handle]
    gdi.RestoreDC.argtypes = [handle, ctypes.c_int]
    gdi.IntersectClipRect.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    gdi.SetTextAlign.argtypes = [handle, wintypes.UINT]
    gdi.GetTextExtentPoint32W.argtypes = [
        handle, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(_SIZE),
    ]
    gdi.GetTextExtentPoint32W.restype = wintypes.BOOL
    gdi.GdiFlush.argtypes = []
    gdi.GetDIBits.argtypes = [
        handle,
        handle,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
    ]
    user.DrawTextW.argtypes = [
        handle, wintypes.LPCWSTR, ctypes.c_int,
        ctypes.POINTER(wintypes.RECT), wintypes.UINT,
    ]
    gdi.TextOutW.argtypes = [
        handle, ctypes.c_int, ctypes.c_int, wintypes.LPCWSTR, ctypes.c_int,
    ]

    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        raise ctypes.WinError(ctypes.get_last_error())
    bitmap_info = _BITMAPINFO()
    bitmap_info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bitmap_info.bmiHeader.biWidth = width
    bitmap_info.bmiHeader.biHeight = -height
    bitmap_info.bmiHeader.biPlanes = 1
    bitmap_info.bmiHeader.biBitCount = 32
    bitmap_info.bmiHeader.biCompression = 0
    bits = ctypes.c_void_p()
    bitmap = gdi.CreateDIBSection(
        dc, ctypes.byref(bitmap_info), 0, ctypes.byref(bits), None, 0
    )
    if not bitmap or not bits.value:
        gdi.DeleteDC(dc)
        raise ctypes.WinError(ctypes.get_last_error())
    old_bitmap = gdi.SelectObject(dc, bitmap)
    ctypes.memset(bits.value, 255, width * height * 4)
    gdi.SetBkMode(dc, 1)

    font_cache: dict[tuple[int, bool, int], int] = {}
    null_brush = gdi.GetStockObject(5)
    white_brush = gdi.GetStockObject(0)

    def px(value: float) -> int:
        return round(value * scale_x)

    def py(value: float) -> int:
        return round(value * scale_y)

    def x_map(value: float) -> float:
        return layout["left"] + (value - X_MIN) / (X_MAX - X_MIN) * layout["plot_width"]

    def y_map(value: float) -> float:
        return layout["bottom"] - value / layout["y_upper"] * layout["plot_height"]

    def font(size_svg: float, bold: bool = False, rotation: int = 0):
        key = (round(size_svg * scale_y), bold, rotation)
        if key not in font_cache:
            font_cache[key] = gdi.CreateFontW(
                -max(1, key[0]), 0, rotation, rotation,
                700 if bold else 400, 0, 0, 0, 1, 0, 0, 4, 0, "Arial"
            )
            if not font_cache[key]:
                raise ctypes.WinError(ctypes.get_last_error())
        return font_cache[key]

    def text(
        value: str,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        size: float,
        *,
        bold: bool = False,
        align: str = "left",
    ) -> None:
        gdi.SetTextColor(dc, _colorref("#111111"))
        runs = _co2_text_runs(value)
        run_widths: list[int] = []
        for run_text, font_scale, _ in runs:
            run_font = font(size * font_scale, bold)
            old_font = gdi.SelectObject(dc, run_font)
            extent = _SIZE()
            if run_text and not gdi.GetTextExtentPoint32W(
                dc, run_text, len(run_text), ctypes.byref(extent)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            run_widths.append(extent.cx if run_text else 0)
            gdi.SelectObject(dc, old_font)

        total_width = sum(run_widths)
        left_px = px(x1)
        right_px = px(x2)
        if align == "center":
            cursor_x = round((left_px + right_px - total_width) / 2)
        elif align == "right":
            cursor_x = right_px - total_width
        else:
            cursor_x = left_px

        flags = 0x20 | 0x04 | 0x100 | 0x800
        for (run_text, font_scale, down_shift), run_width in zip(runs, run_widths):
            if not run_text:
                continue
            run_font = font(size * font_scale, bold)
            old_font = gdi.SelectObject(dc, run_font)
            # DrawText vertically centers each run independently. Compensate for
            # the smaller font before applying the requested subscript shift.
            baseline_compensation = 0.5 * (1.0 - font_scale)
            shift_px = round(
                size * (baseline_compensation + down_shift) * scale_y
            )
            rect = wintypes.RECT(
                cursor_x,
                py(y1) + shift_px,
                cursor_x + run_width + max(2, round(2 * scale_x)),
                py(y2) + shift_px,
            )
            if not user.DrawTextW(dc, run_text, len(run_text), ctypes.byref(rect), flags):
                raise ctypes.WinError(ctypes.get_last_error())
            gdi.SelectObject(dc, old_font)
            cursor_x += run_width

    def line(
        x1: float, y1: float, x2: float, y2: float, color: str, width_svg: float
    ) -> None:
        pen = gdi.CreatePen(0, max(1, round(width_svg * scale_x)), _colorref(color))
        if not pen:
            raise ctypes.WinError(ctypes.get_last_error())
        old_pen = gdi.SelectObject(dc, pen)
        gdi.MoveToEx(dc, px(x1), py(y1), None)
        if not gdi.LineTo(dc, px(x2), py(y2)):
            raise ctypes.WinError(ctypes.get_last_error())
        gdi.SelectObject(dc, old_pen)
        gdi.DeleteObject(pen)

    def polyline(points, color: str, width_svg: float) -> None:
        if not points:
            return
        pen = gdi.CreatePen(0, max(1, round(width_svg * scale_x)), _colorref(color))
        if not pen:
            raise ctypes.WinError(ctypes.get_last_error())
        old_pen = gdi.SelectObject(dc, pen)
        first_x, first_y = points[0]
        gdi.MoveToEx(dc, px(first_x), py(first_y), None)
        for point_x, point_y in points[1:]:
            gdi.LineTo(dc, px(point_x), py(point_y))
        gdi.SelectObject(dc, old_pen)
        gdi.DeleteObject(pen)

    def marker(kind: str, x: float, y: float, color: str, size: float = 7.0) -> None:
        half = size / 2.0
        pen = gdi.CreatePen(0, max(1, round(2.2 * scale_x)), _colorref(color))
        if not pen:
            raise ctypes.WinError(ctypes.get_last_error())
        old_pen = gdi.SelectObject(dc, pen)
        old_brush = gdi.SelectObject(dc, white_brush)
        coords = (px(x - half), py(y - half), px(x + half), py(y + half))
        if kind == "circle":
            gdi.Ellipse(dc, *coords)
        else:
            gdi.Rectangle(dc, *coords)
        gdi.SelectObject(dc, old_brush)
        gdi.SelectObject(dc, old_pen)
        gdi.DeleteObject(pen)

    try:
        text(plot["title"], 0, 1, SVG_WIDTH, 40, 24, bold=True, align="center")

        legend_left = 34.0
        column_width = (SVG_WIDTH - 2 * legend_left) / layout["legend_columns"]
        for index, entry in enumerate(layout["entries"]):
            row = index // layout["legend_columns"]
            column = index % layout["legend_columns"]
            x0 = legend_left + column * column_width
            y0 = layout["legend_first_y"] + row * layout["legend_row_gap"]
            line(
                x0, y0, x0 + 24, y0, entry["color"],
                3.6 if entry["role"] == "simulation" else 2.4,
            )
            if entry["role"] == "simulation":
                marker(entry["marker"], x0 + 12, y0, entry["color"], 6.5)
            text(
                entry["label"], x0 + 30, y0 - 9, x0 + column_width, y0 + 10, 14,
                bold=entry["role"] == "simulation",
            )

        saved_dc = gdi.SaveDC(dc)
        gdi.IntersectClipRect(
            dc,
            px(layout["left"]),
            py(layout["top"]),
            px(layout["left"] + layout["plot_width"]),
            py(layout["bottom"]),
        )
        for entry in plot["references"]:
            polyline(
                [(x_map(t), y_map(m)) for t, m in entry["points"]],
                entry["color"],
                2.4,
            )
        simulation = plot["user"]
        polyline(
            [(x_map(t), y_map(m)) for t, m in simulation["points"]],
            simulation["color"],
            3.6,
        )
        for time_h, mass_g in simulation["points"]:
            marker(
                simulation["marker"], x_map(time_h), y_map(mass_g),
                simulation["color"],
            )
        gdi.RestoreDC(dc, saved_dc)

        pen = gdi.CreatePen(0, max(1, round(2.0 * scale_x)), _colorref("#111111"))
        old_pen = gdi.SelectObject(dc, pen)
        old_brush = gdi.SelectObject(dc, null_brush)
        gdi.Rectangle(
            dc,
            px(layout["left"]),
            py(layout["top"]),
            px(layout["left"] + layout["plot_width"]),
            py(layout["bottom"]),
        )
        gdi.SelectObject(dc, old_brush)
        gdi.SelectObject(dc, old_pen)
        gdi.DeleteObject(pen)

        x_major = [float(value) for value in range(0, 121, 20)]
        x_minor = [float(value) for value in range(10, 120, 10) if value % 20]
        for value in x_minor:
            x_value = x_map(value)
            line(x_value, layout["bottom"], x_value, layout["bottom"] - 4, "#111111", 1)
            line(x_value, layout["top"], x_value, layout["top"] + 4, "#111111", 1)
        for value in x_major:
            x_value = x_map(value)
            line(x_value, layout["bottom"], x_value, layout["bottom"] - 8, "#111111", 1.6)
            line(x_value, layout["top"], x_value, layout["top"] + 8, "#111111", 1.6)
            text(str(int(value)), x_value - 25, 493, x_value + 25, 528, 20, align="center")

        for lower, upper in zip(layout["y_ticks"], layout["y_ticks"][1:]):
            value = 0.5 * (lower + upper)
            y_value = y_map(value)
            line(layout["left"], y_value, layout["left"] + 4, y_value, "#111111", 1)
            line(
                SVG_WIDTH - layout["right"], y_value,
                SVG_WIDTH - layout["right"] - 4, y_value, "#111111", 1,
            )
        for value in layout["y_ticks"]:
            y_value = y_map(value)
            line(layout["left"], y_value, layout["left"] + 8, y_value, "#111111", 1.6)
            line(
                SVG_WIDTH - layout["right"], y_value,
                SVG_WIDTH - layout["right"] - 8, y_value, "#111111", 1.6,
            )
            text(
                _tick_label(value, layout["y_step"]),
                45, y_value - 14, layout["left"] - 13, y_value + 14, 20, align="right",
            )

        text(
            "Time (h)",
            layout["left"], 531,
            layout["left"] + layout["plot_width"], 572,
            22, bold=True, align="center",
        )
        gdi.SetTextColor(dc, _colorref("#111111"))
        center_y = layout["top"] + layout["plot_height"] / 2
        axis_runs = _co2_text_runs("CO2 Mass (g)")
        axis_widths: list[int] = []
        for run_text, font_scale, _ in axis_runs:
            run_font = font(22 * font_scale, True, 900)
            old_font = gdi.SelectObject(dc, run_font)
            extent = _SIZE()
            if not gdi.GetTextExtentPoint32W(
                dc, run_text, len(run_text), ctypes.byref(extent)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            axis_widths.append(extent.cx)
            gdi.SelectObject(dc, old_font)

        gdi.SetTextAlign(dc, 0x18)
        cursor_y = py(center_y) + round(sum(axis_widths) / 2)
        for (run_text, font_scale, down_shift), run_width in zip(axis_runs, axis_widths):
            run_font = font(22 * font_scale, True, 900)
            old_font = gdi.SelectObject(dc, run_font)
            gdi.TextOutW(
                dc,
                px(27) + round(22 * down_shift * scale_x),
                cursor_y,
                run_text,
                len(run_text),
            )
            gdi.SelectObject(dc, old_font)
            cursor_y -= run_width
        gdi.SetTextAlign(dc, 0)

        if not gdi.GdiFlush():
            raise ctypes.WinError(ctypes.get_last_error())
        gdi.SelectObject(dc, old_bitmap)
        pixel_buffer = ctypes.create_string_buffer(width * height * 4)
        copied_rows = gdi.GetDIBits(
            dc,
            bitmap,
            0,
            height,
            pixel_buffer,
            ctypes.byref(bitmap_info),
            0,
        )
        if copied_rows != height:
            raise ctypes.WinError(ctypes.get_last_error())
        gdi.SelectObject(dc, bitmap)
        raw = pixel_buffer.raw

        def dark_pixel_count(x1: float, y1: float, x2: float, y2: float) -> int:
            left_px = max(0, px(x1))
            right_px = min(width, px(x2))
            top_px = max(0, py(y1))
            bottom_px = min(height, py(y2))
            count = 0
            for row_index in range(top_px, bottom_px):
                row_start = row_index * width * 4
                for column_index in range(left_px, right_px):
                    offset = row_start + column_index * 4
                    blue, green, red = raw[offset : offset + 3]
                    if red < 160 and green < 160 and blue < 160:
                        count += 1
            return count

        legend_left = 34.0
        column_width = (SVG_WIDTH - 2 * legend_left) / layout["legend_columns"]
        missing_labels = []
        for index, entry in enumerate(layout["entries"]):
            row = index // layout["legend_columns"]
            column = index % layout["legend_columns"]
            x0 = legend_left + column * column_width
            y0 = layout["legend_first_y"] + row * layout["legend_row_gap"]
            if dark_pixel_count(x0 + 28, y0 - 10, x0 + column_width, y0 + 11) < 50:
                missing_labels.append(entry["label"])
        if missing_labels:
            raise RuntimeError(
                "Native GDI legend verification failed for: "
                + ", ".join(missing_labels)
            )

        scanlines = bytearray()
        row_bytes = width * 4
        for row in range(height):
            bgra = raw[row * row_bytes : (row + 1) * row_bytes]
            rgb = bytearray(width * 3)
            rgb[0::3] = bgra[2::4]
            rgb[1::3] = bgra[1::4]
            rgb[2::3] = bgra[0::4]
            scanlines.append(0)
            scanlines.extend(rgb)
        pixels_per_meter = round(int(style["dpi"]) / 0.0254)
        png = bytearray(b"\x89PNG\r\n\x1a\n")
        png.extend(_png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        png.extend(_png_chunk(b"pHYs", struct.pack(">IIB", pixels_per_meter, pixels_per_meter, 1)))
        png.extend(_png_chunk(b"IDAT", zlib.compress(bytes(scanlines), 6)))
        png.extend(_png_chunk(b"IEND", b""))
        path.write_bytes(bytes(png))
    finally:
        for handle in font_cache.values():
            if handle:
                gdi.DeleteObject(handle)
        gdi.SelectObject(dc, old_bitmap)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)


def _pdf_escape(value: str) -> str:
    """
    return value.replace("\", "\\").replace("(", "\\(").replace(")", "\\)")


def _text_width(value: str, size: float) -> float:
    """
    slash = chr(92)
    return value.replace(slash, slash * 2).replace("(", slash + "(").replace(")", slash + ")")


def _text_width(value: str, size: float) -> float:
    width = 0.0
    for character in value:
        if character == " ":
            width += 0.278
        elif character in "ilI.,'":
            width += 0.278
        elif character in "MW@":
            width += 0.889
        elif character in "GOQ":
            width += 0.778
        elif character == "C":
            width += 0.722
        elif character.isupper():
            width += 0.667
        elif character.isdigit():
            width += 0.556
        elif character in "mw":
            width += 0.778
        elif character in "frt":
            width += 0.333
        else:
            width += 0.556
    return width * size


def _co2_rich_text_width(value: str, size: float) -> float:
    return sum(
        _text_width(run_text, size * font_scale)
        for run_text, font_scale, _ in _co2_text_runs(value)
    )


def _write_native_pdf(plot: dict, style: dict, path: Path) -> None:
    scale = 0.5
    page_width = SVG_WIDTH * scale
    page_height = SVG_HEIGHT * scale
    layout = _layout(plot)
    commands: list[str] = ["1 1 1 rg 0 0 396 288 re f"]

    def pdf_x(value: float) -> float:
        return value * scale

    def pdf_y(value: float) -> float:
        return page_height - value * scale

    def x_map(value: float) -> float:
        return layout["left"] + (value - X_MIN) / (X_MAX - X_MIN) * layout["plot_width"]

    def y_map(value: float) -> float:
        return layout["bottom"] - value / layout["y_upper"] * layout["plot_height"]

    def stroke_color(value: str) -> None:
        red, green, blue = _hex_rgb(value)
        commands.append(f"{red / 255:.5f} {green / 255:.5f} {blue / 255:.5f} RG")

    def line(x1, y1, x2, y2, color, width_svg) -> None:
        stroke_color(color)
        commands.append(
            f"{width_svg * scale:.3f} w {pdf_x(x1):.3f} {pdf_y(y1):.3f} m "
            f"{pdf_x(x2):.3f} {pdf_y(y2):.3f} l S"
        )

    def polyline(points, color, width_svg) -> None:
        if not points:
            return
        stroke_color(color)
        parts = [
            f"{width_svg * scale:.3f} w",
            f"{pdf_x(points[0][0]):.3f} {pdf_y(points[0][1]):.3f} m",
        ]
        parts.extend(
            f"{pdf_x(point_x):.3f} {pdf_y(point_y):.3f} l"
            for point_x, point_y in points[1:]
        )
        parts.append("S")
        commands.append(" ".join(parts))

    def marker(kind, x, y, color, size=7.0) -> None:
        stroke_color(color)
        commands.append("1 1 1 rg")
        center_x, center_y = pdf_x(x), pdf_y(y)
        radius = size * scale / 2.0
        if kind == "circle":
            kappa = radius * 0.5522847498
            commands.append(
                f"{2.2 * scale:.3f} w "
                f"{center_x + radius:.3f} {center_y:.3f} m "
                f"{center_x + radius:.3f} {center_y + kappa:.3f} "
                f"{center_x + kappa:.3f} {center_y + radius:.3f} "
                f"{center_x:.3f} {center_y + radius:.3f} c "
                f"{center_x - kappa:.3f} {center_y + radius:.3f} "
                f"{center_x - radius:.3f} {center_y + kappa:.3f} "
                f"{center_x - radius:.3f} {center_y:.3f} c "
                f"{center_x - radius:.3f} {center_y - kappa:.3f} "
                f"{center_x - kappa:.3f} {center_y - radius:.3f} "
                f"{center_x:.3f} {center_y - radius:.3f} c "
                f"{center_x + kappa:.3f} {center_y - radius:.3f} "
                f"{center_x + radius:.3f} {center_y - kappa:.3f} "
                f"{center_x + radius:.3f} {center_y:.3f} c B"
            )
        else:
            commands.append(
                f"{2.2 * scale:.3f} w {center_x - radius:.3f} "
                f"{center_y - radius:.3f} {2 * radius:.3f} {2 * radius:.3f} re B"
            )

    def text(value, x, y, size_svg, *, bold=False, align="left") -> None:
        size = size_svg * scale
        x_value = pdf_x(x)
        total_width = _co2_rich_text_width(value, size)
        if align == "center":
            x_value -= total_width / 2.0
        elif align == "right":
            x_value -= total_width
        font_name = "F2" if bold else "F1"
        for run_text, font_scale, down_shift in _co2_text_runs(value):
            run_size = size * font_scale
            commands.append(
                f"0 0 0 rg BT /{font_name} {run_size:.3f} Tf "
                f"1 0 0 1 {x_value:.3f} {pdf_y(y) - size * down_shift:.3f} Tm "
                f"({_pdf_escape(run_text)}) Tj ET"
            )
            x_value += _text_width(run_text, run_size)

    text(plot["title"], SVG_WIDTH / 2, 28, 24, bold=True, align="center")

    legend_left = 34.0
    column_width = (SVG_WIDTH - 2 * legend_left) / layout["legend_columns"]
    for index, entry in enumerate(layout["entries"]):
        row = index // layout["legend_columns"]
        column = index % layout["legend_columns"]
        x0 = legend_left + column * column_width
        y0 = layout["legend_first_y"] + row * layout["legend_row_gap"]
        line(
            x0, y0, x0 + 24, y0, entry["color"],
            3.6 if entry["role"] == "simulation" else 2.4,
        )
        if entry["role"] == "simulation":
            marker(entry["marker"], x0 + 12, y0, entry["color"], 6.5)
        text(
            entry["label"], x0 + 30, y0 + 4.5, 14,
            bold=entry["role"] == "simulation",
        )

    clip_x = pdf_x(layout["left"])
    clip_y = pdf_y(layout["bottom"])
    clip_width = layout["plot_width"] * scale
    clip_height = layout["plot_height"] * scale
    commands.append(f"q {clip_x:.3f} {clip_y:.3f} {clip_width:.3f} {clip_height:.3f} re W n")
    for entry in plot["references"]:
        polyline(
            [(x_map(t), y_map(m)) for t, m in entry["points"]],
            entry["color"],
            2.4,
        )
    simulation = plot["user"]
    polyline(
        [(x_map(t), y_map(m)) for t, m in simulation["points"]],
        simulation["color"],
        3.6,
    )
    for time_h, mass_g in simulation["points"]:
        marker(simulation["marker"], x_map(time_h), y_map(mass_g), simulation["color"])
    commands.append("Q")

    stroke_color("#111111")
    commands.append(
        f"{2 * scale:.3f} w {pdf_x(layout['left']):.3f} {pdf_y(layout['bottom']):.3f} "
        f"{layout['plot_width'] * scale:.3f} {layout['plot_height'] * scale:.3f} re S"
    )

    x_major = [float(value) for value in range(0, 121, 20)]
    x_minor = [float(value) for value in range(10, 120, 10) if value % 20]
    for value in x_minor:
        x_value = x_map(value)
        line(x_value, layout["bottom"], x_value, layout["bottom"] - 4, "#111111", 1)
        line(x_value, layout["top"], x_value, layout["top"] + 4, "#111111", 1)
    for value in x_major:
        x_value = x_map(value)
        line(x_value, layout["bottom"], x_value, layout["bottom"] - 8, "#111111", 1.6)
        line(x_value, layout["top"], x_value, layout["top"] + 8, "#111111", 1.6)
        text(str(int(value)), x_value, 513, 20, align="center")

    for lower, upper in zip(layout["y_ticks"], layout["y_ticks"][1:]):
        value = 0.5 * (lower + upper)
        y_value = y_map(value)
        line(layout["left"], y_value, layout["left"] + 4, y_value, "#111111", 1)
        line(
            SVG_WIDTH - layout["right"], y_value,
            SVG_WIDTH - layout["right"] - 4, y_value, "#111111", 1,
        )
    for value in layout["y_ticks"]:
        y_value = y_map(value)
        line(layout["left"], y_value, layout["left"] + 8, y_value, "#111111", 1.6)
        line(
            SVG_WIDTH - layout["right"], y_value,
            SVG_WIDTH - layout["right"] - 8, y_value, "#111111", 1.6,
        )
        text(_tick_label(value, layout["y_step"]), layout["left"] - 13, y_value + 6, 20, align="right")

    text(
        "Time (h)",
        layout["left"] + layout["plot_width"] / 2,
        553,
        22,
        bold=True,
        align="center",
    )
    label = "CO2 Mass (g)"
    label_size = 22 * scale
    label_width = _co2_rich_text_width(label, label_size)
    label_center_y = pdf_y(layout["top"] + layout["plot_height"] / 2)
    label_cursor = label_center_y - label_width / 2.0
    for run_text, font_scale, down_shift in _co2_text_runs(label):
        run_size = label_size * font_scale
        commands.append(
            f"0 0 0 rg BT /F2 {run_size:.3f} Tf 0 1 -1 0 "
            f"{pdf_x(27) + label_size * down_shift:.3f} {label_cursor:.3f} Tm "
            f"({_pdf_escape(run_text)}) Tj ET"
        )
        label_cursor += _text_width(run_text, run_size)

    content = ("\n".join(commands) + "\n").encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 396 288] "
            b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> "
            b"/Contents 4 0 R >>"
        ),
        b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Producer (FluidFlower native vector renderer) >>",
    ]
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(obj)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 7 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    path.write_bytes(bytes(output))


def render_native(plot: dict, style: dict, png_path: Path, pdf_path: Path) -> None:
    """Render one plot to a 600 dpi PNG and an editable vector PDF."""
    _write_native_png(plot, style, png_path)
    _write_native_pdf(plot, style, pdf_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render one FluidFlower plot natively.")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--png", required=True)
    parser.add_argument("--pdf", required=True)
    args = parser.parse_args()
    payload = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    render_native(
        payload["plot"],
        payload["style"],
        Path(args.png).resolve(),
        Path(args.pdf).resolve(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
