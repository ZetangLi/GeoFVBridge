#!/usr/bin/env python3
"""Generate reproducible FluidFlower mass-evolution comparison figures.

The script intentionally uses only the Python standard library. It writes SVG
directly and uses the native Windows renderer by default; Chromium remains an
optional rendering backend for other environments.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from pathlib import Path


X_MIN = 0.0
X_MAX = 120.0
BOUNDARY_TOLERANCE_H = 0.25


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create FluidFlower mass-evolution comparison figures."
    )
    parser.add_argument(
        "--config",
        default="config/comparison_config.json",
        help="JSON configuration file (default: config/comparison_config.json)",
    )
    parser.add_argument("--project-root", help="Override the FluidFlower project root")
    parser.add_argument("--simulation-dir", help="Override the simulation data directory")
    parser.add_argument("--reference-root", help="Override the extracted reference-data root")
    parser.add_argument("--output-dir", help="Override the comparison output directory")
    parser.add_argument(
        "--browser",
        help="Override the Chrome/Edge executable used for PDF and PNG rendering",
    )
    parser.add_argument(
        "--renderer",
        choices=("auto", "native", "browser"),
        default="auto",
        help="Rendering backend: auto, native Windows GDI/PDF, or Chromium browser",
    )
    return parser.parse_args()


def discover_project_root(start: Path) -> Path:
    start = start.resolve()
    candidates = [start] + list(start.parents)
    for candidate in candidates:
        if (
            (candidate / "4_comparison" / "config" / "comparison_config.json").is_file()
            and (candidate / "4_comparison" / "simulation_data").is_dir()
        ):
            return candidate
    raise FileNotFoundError(
        "Could not auto-detect the FluidFlower project root. "
        "Use --project-root to specify it."
    )


def resolve_against_root(value: str, project_root: Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (project_root / path).resolve()


def portable_path(path: Path, project_root: Path) -> str:
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def validate_config_paths_are_relative(config: dict) -> None:
    absolute = []
    for section in ("paths", "simulation_files", "reference_files"):
        for key, value in config.get(section, {}).items():
            if Path(str(value)).is_absolute():
                absolute.append(f"{section}.{key}={value}")
    if absolute:
        raise ValueError(
            "The configuration must contain portable relative paths only:\n  "
            + "\n  ".join(absolute)
        )


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def number(row: dict[str, str], column: str, context: str) -> float:
    try:
        value = float(row[column])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid numeric value for {context}.{column}: {row}") from exc
    if not math.isfinite(value):
        raise ValueError(f"Non-finite value for {context}.{column}: {value}")
    return value


def normalize_time(value: float) -> float | None:
    if X_MIN <= value <= X_MAX:
        return value
    if X_MIN - BOUNDARY_TOLERANCE_H <= value < X_MIN:
        return X_MIN
    if X_MAX < value <= X_MAX + BOUNDARY_TOLERANCE_H:
        return X_MAX
    return None


def sanitize_points(
    rows: list[dict[str, str]],
    time_column: str,
    mass_column: str,
    context: str,
) -> list[tuple[float, float]]:
    grouped: dict[float, list[float]] = defaultdict(list)
    for row in rows:
        time_h = normalize_time(number(row, time_column, context))
        if time_h is None:
            continue
        mass_g = number(row, mass_column, context)
        if mass_g < -1.0e-9:
            raise ValueError(f"Negative mass in {context}: {mass_g} g")
        mass_g = max(0.0, mass_g)
        grouped[round(time_h, 9)].append(mass_g)

    points = sorted((t, sum(values) / len(values)) for t, values in grouped.items())
    if not points:
        raise ValueError(f"No valid data points found for {context}")
    for previous, current in zip(points, points[1:]):
        if not current[0] > previous[0]:
            raise ValueError(f"Time is not strictly increasing in {context}")
    return points


def grouped_points(
    rows: list[dict[str, str]],
    series_column: str,
    time_column: str,
    mass_column: str,
    context: str,
) -> dict[str, list[tuple[float, float]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[row[series_column]].append(row)
    return {
        key: sanitize_points(value, time_column, mass_column, f"{context}:{key}")
        for key, value in sorted(grouped.items())
    }


def interpolate(points: list[tuple[float, float]], x: float) -> float:
    xs = [item[0] for item in points]
    index = bisect.bisect_left(xs, x)
    if index < len(points) and math.isclose(points[index][0], x, abs_tol=1.0e-9):
        return points[index][1]
    if index == 0 or index == len(points):
        raise ValueError(f"Interpolation requested outside data range at {x} h")
    x0, y0 = points[index - 1]
    x1, y1 = points[index]
    fraction = (x - x0) / (x1 - x0)
    return y0 + fraction * (y1 - y0)


def sum_mobile_immobile(
    mobile: dict[str, list[tuple[float, float]]],
    immobile: dict[str, list[tuple[float, float]]],
    context: str,
) -> dict[str, list[tuple[float, float]]]:
    if set(mobile) != set(immobile):
        raise ValueError(
            f"Mobile/immobile groups do not match in {context}: "
            f"mobile={sorted(mobile)}, immobile={sorted(immobile)}"
        )
    result = {}
    for group in sorted(mobile):
        mobile_points = mobile[group]
        immobile_points = immobile[group]
        lower = max(mobile_points[0][0], immobile_points[0][0], X_MIN)
        upper = min(mobile_points[-1][0], immobile_points[-1][0], X_MAX)
        time_grid = sorted(
            {
                t
                for t, _ in mobile_points + immobile_points
                if lower <= t <= upper
            }
            | {lower, upper}
        )
        result[group] = [
            (t, interpolate(mobile_points, t) + interpolate(immobile_points, t))
            for t in time_grid
        ]
    return result


def write_rows(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def nice_axis_upper(value: float, target_ticks: int = 5) -> tuple[float, list[float]]:
    if not math.isfinite(value) or value <= 0:
        upper = 0.1
        return upper, [i * upper / target_ticks for i in range(target_ticks + 1)]
    raw_step = value / target_ticks
    magnitude = 10 ** math.floor(math.log10(raw_step))
    residual = raw_step / magnitude
    if residual <= 1:
        step = magnitude
    elif residual <= 2:
        step = 2 * magnitude
    elif residual <= 2.5:
        step = 2.5 * magnitude
    elif residual <= 5:
        step = 5 * magnitude
    else:
        step = 10 * magnitude
    upper = math.ceil(value / step - 1.0e-12) * step
    ticks = [i * step for i in range(int(round(upper / step)) + 1)]
    return upper, ticks


def tick_label(value: float, step: float) -> str:
    if abs(value) < 1.0e-14:
        return "0"
    if step >= 1.0 and math.isclose(step, round(step), rel_tol=1.0e-12):
        return f"{value:.0f}"
    decimals = max(1, -math.floor(math.log10(step)) + 1)
    return f"{value:.{decimals}f}".rstrip("0").rstrip(".")


def svg_polyline(points: list[tuple[float, float]], x_map, y_map) -> str:
    commands = []
    for index, (x_value, y_value) in enumerate(points):
        command = "M" if index == 0 else "L"
        commands.append(f"{command}{x_map(x_value):.3f},{y_map(y_value):.3f}")
    return " ".join(commands)


def marker_svg(shape: str, x: float, y: float, color: str, size: float = 6.5) -> str:
    if shape == "circle":
        return (
            f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{size / 2:.3f}" '
            f'fill="white" stroke="{color}" stroke-width="2.2"/>'
        )
    half = size / 2
    return (
        f'<rect x="{x - half:.3f}" y="{y - half:.3f}" '
        f'width="{size:.3f}" height="{size:.3f}" fill="white" '
        f'stroke="{color}" stroke-width="2.2"/>'
    )


def display_text(value: str) -> str:
    """Format chemical formulas for rendered SVG/HTML text only."""
    return str(value).replace("CO2", "CO\u2082")


def build_svg(plot: dict, style: dict) -> str:
    width = 792.0
    height = 576.0
    left = 105.0
    right = 26.0
    bottom = 486.0
    entries = [plot["user"]] + plot["references"]
    legend_columns = int(plot["legend_columns"])
    legend_rows = math.ceil(len(entries) / legend_columns)
    legend_first_y = 53.0
    legend_row_gap = 20.0
    top = legend_first_y + (legend_rows - 1) * legend_row_gap + 27.0
    plot_width = width - left - right
    plot_height = bottom - top

    all_values = [mass for series in entries for _, mass in series["points"]]
    y_upper, y_ticks = nice_axis_upper(max(all_values))
    y_step = y_ticks[1] - y_ticks[0] if len(y_ticks) > 1 else y_upper

    def x_map(value: float) -> float:
        return left + (value - X_MIN) / (X_MAX - X_MIN) * plot_width

    def y_map(value: float) -> float:
        return bottom - value / y_upper * plot_height

    font = escape(style["font_family"], quote=True)
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{style["width_in"]}in" '
            f'height="{style["height_in"]}in" viewBox="0 0 {width:.0f} {height:.0f}" '
            f'role="img" aria-label="{escape(display_text(plot["title"]), quote=True)}">'
        ),
        '<rect width="100%" height="100%" fill="white"/>',
        '<defs><clipPath id="plot-area"><rect '
        f'x="{left}" y="{top}" width="{plot_width}" height="{plot_height}"/>'
        '</clipPath></defs>',
        (
            f'<g font-family="{font}" fill="#111111" '
            'shape-rendering="geometricPrecision" text-rendering="geometricPrecision">'
        ),
        (
            f'<text x="{width / 2:.1f}" y="28" text-anchor="middle" '
            f'font-size="24" font-weight="700">{escape(display_text(plot["title"]))}</text>'
        ),
    ]

    legend_left = 34.0
    legend_width = width - 2 * legend_left
    column_width = legend_width / legend_columns
    for index, entry in enumerate(entries):
        row = index // legend_columns
        column = index % legend_columns
        x0 = legend_left + column * column_width
        y0 = legend_first_y + row * legend_row_gap
        parts.append(
            f'<line x1="{x0:.2f}" y1="{y0:.2f}" x2="{x0 + 24:.2f}" y2="{y0:.2f}" '
            f'stroke="{entry["color"]}" stroke-width="{3.6 if entry["role"] == "simulation" else 2.4}"/>'
        )
        if entry["role"] == "simulation":
            parts.append(marker_svg(entry["marker"], x0 + 12, y0, entry["color"], 6.5))
        parts.append(
            f'<text x="{x0 + 30:.2f}" y="{y0 + 4.5:.2f}" font-size="14" '
            f'font-weight="{700 if entry["role"] == "simulation" else 400}">'
            f'{escape(display_text(entry["label"]))}</text>'
        )

    # Curves are clipped to the plotting rectangle.
    parts.append('<g clip-path="url(#plot-area)">')
    for entry in plot["references"]:
        path_data = svg_polyline(entry["points"], x_map, y_map)
        parts.append(
            f'<path d="{path_data}" fill="none" stroke="{entry["color"]}" '
            'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    user = plot["user"]
    user_path = svg_polyline(user["points"], x_map, y_map)
    parts.append(
        f'<path d="{user_path}" fill="none" stroke="{user["color"]}" '
        'stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/>'
    )
    for time_h, mass_g in user["points"]:
        parts.append(marker_svg(user["marker"], x_map(time_h), y_map(mass_g), user["color"]))
    parts.append('</g>')

    # Four visible spines.
    parts.extend(
        [
            f'<rect x="{left}" y="{top}" width="{plot_width}" height="{plot_height}" '
            'fill="none" stroke="#111111" stroke-width="2"/>',
        ]
    )

    x_major = [float(value) for value in range(0, 121, 20)]
    x_minor = [float(value) for value in range(10, 120, 10) if value % 20]
    for value in x_minor:
        x = x_map(value)
        parts.append(f'<line x1="{x:.2f}" y1="{bottom}" x2="{x:.2f}" y2="{bottom - 4}" stroke="#111" stroke-width="1"/>')
        parts.append(f'<line x1="{x:.2f}" y1="{top}" x2="{x:.2f}" y2="{top + 4}" stroke="#111" stroke-width="1"/>')
    for value in x_major:
        x = x_map(value)
        parts.append(f'<line x1="{x:.2f}" y1="{bottom}" x2="{x:.2f}" y2="{bottom - 8}" stroke="#111" stroke-width="1.6"/>')
        parts.append(f'<line x1="{x:.2f}" y1="{top}" x2="{x:.2f}" y2="{top + 8}" stroke="#111" stroke-width="1.6"/>')
        parts.append(f'<text x="{x:.2f}" y="513" text-anchor="middle" font-size="20">{int(value)}</text>')

    for lower, upper in zip(y_ticks, y_ticks[1:]):
        value = 0.5 * (lower + upper)
        y = y_map(value)
        parts.append(f'<line x1="{left}" y1="{y:.2f}" x2="{left + 4}" y2="{y:.2f}" stroke="#111" stroke-width="1"/>')
        parts.append(f'<line x1="{width - right}" y1="{y:.2f}" x2="{width - right - 4}" y2="{y:.2f}" stroke="#111" stroke-width="1"/>')
    for value in y_ticks:
        y = y_map(value)
        parts.append(f'<line x1="{left}" y1="{y:.2f}" x2="{left + 8}" y2="{y:.2f}" stroke="#111" stroke-width="1.6"/>')
        parts.append(f'<line x1="{width - right}" y1="{y:.2f}" x2="{width - right - 8}" y2="{y:.2f}" stroke="#111" stroke-width="1.6"/>')
        parts.append(
            f'<text x="{left - 13}" y="{y + 6:.2f}" text-anchor="end" font-size="20">'
            f'{tick_label(value, y_step)}</text>'
        )

    parts.extend(
        [
            f'<text x="{left + plot_width / 2:.2f}" y="553" text-anchor="middle" '
            'font-size="22" font-weight="700">Time (h)</text>',
            f'<text x="27" y="{top + plot_height / 2:.2f}" text-anchor="middle" '
            f'transform="rotate(-90 27 {top + plot_height / 2:.2f})" '
            f'font-size="22" font-weight="700">{display_text("CO2 Mass (g)")}</text>',
            '</g></svg>',
        ]
    )
    return "\n".join(parts)


def html_wrapper(svg_text: str, style: dict) -> str:
    width_px = round(float(style["width_in"]) * int(style["dpi"]))
    height_px = round(float(style["height_in"]) * int(style["dpi"]))
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
@page {{ size: {style['width_in']}in {style['height_in']}in; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: white; overflow: hidden; }}
svg {{ display: block; }}
@media screen {{
  html, body {{ width: {width_px}px; height: {height_px}px; }}
  svg {{ width: {width_px}px; height: {height_px}px; }}
}}
@media print {{
  html, body {{ width: {style['width_in']}in; height: {style['height_in']}in; }}
  svg {{ width: {style['width_in']}in; height: {style['height_in']}in; }}
}}
</style></head><body>{svg_text}</body></html>"""


def find_browser(override: str | None) -> Path:
    if override:
        path = Path(override).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Browser executable not found: {path}")
        return path
    for environment_variable in ("CHROME_PATH", "EDGE_PATH"):
        if os.environ.get(environment_variable):
            path = Path(os.environ[environment_variable]).expanduser()
            if path.is_file():
                return path.resolve()
    for executable in ("chrome", "google-chrome", "msedge", "chromium"):
        located = shutil.which(executable)
        if located:
            return Path(located).resolve()

    candidates = []
    for base_name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(base_name)
        if not base:
            continue
        candidates.extend(
            [
                Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe",
                Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            ]
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(
        "Chrome/Edge was not found. Install a Chromium browser or pass --browser."
    )


def run_renderer(command: list[str], expected: Path, context: str) -> None:
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    if completed.returncode != 0 or not expected.is_file() or expected.stat().st_size == 0:
        raise RuntimeError(
            f"Browser rendering failed for {context}.\n"
            f"Return code: {completed.returncode}\n"
            f"stdout: {completed.stdout[-2000:]}\n"
            f"stderr: {completed.stderr[-2000:]}"
        )


def png_chunks(data: bytes):
    position = 8
    while position < len(data):
        length = struct.unpack(">I", data[position : position + 4])[0]
        chunk_type = data[position + 4 : position + 8]
        chunk_data = data[position + 8 : position + 8 + length]
        crc = data[position + 8 + length : position + 12 + length]
        yield chunk_type, chunk_data, crc
        position += 12 + length


def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


def set_png_dpi(path: Path, dpi: int) -> None:
    raw = path.read_bytes()
    signature = b"\x89PNG\r\n\x1a\n"
    if not raw.startswith(signature):
        raise ValueError(f"Not a PNG file: {path}")
    pixels_per_meter = round(dpi / 0.0254)
    physical = struct.pack(">IIB", pixels_per_meter, pixels_per_meter, 1)
    rebuilt = bytearray(signature)
    inserted = False
    for chunk_type, chunk_data, _ in png_chunks(raw):
        if chunk_type == b"pHYs":
            continue
        rebuilt.extend(png_chunk(chunk_type, chunk_data))
        if chunk_type == b"IHDR" and not inserted:
            rebuilt.extend(png_chunk(b"pHYs", physical))
            inserted = True
    path.write_bytes(bytes(rebuilt))


def png_metadata(path: Path) -> dict:
    raw = path.read_bytes()
    width = height = x_ppm = y_ppm = unit = None
    for chunk_type, chunk_data, _ in png_chunks(raw):
        if chunk_type == b"IHDR":
            width, height = struct.unpack(">II", chunk_data[:8])
        elif chunk_type == b"pHYs":
            x_ppm, y_ppm, unit = struct.unpack(">IIB", chunk_data)
    return {
        "width_px": width,
        "height_px": height,
        "x_pixels_per_meter": x_ppm,
        "y_pixels_per_meter": y_ppm,
        "unit_is_meter": unit == 1,
    }


def render_plot(
    plot: dict,
    style: dict,
    browser: Path | None,
    renderer_mode: str,
    output_dir: Path,
    profile_root: Path,
) -> list[Path]:
    category_dir = output_dir / "figures" / plot["category"]
    source_dir = output_dir / "render_sources" / plot["category"]
    category_dir.mkdir(parents=True, exist_ok=True)
    source_dir.mkdir(parents=True, exist_ok=True)
    svg_path = source_dir / f"{plot['filename']}.svg"
    html_path = source_dir / f"{plot['filename']}.html"
    png_path = category_dir / f"{plot['filename']}.png"
    pdf_path = category_dir / f"{plot['filename']}.pdf"

    svg_text = build_svg(plot, style)
    svg_path.write_text(svg_text, encoding="utf-8")
    html_path.write_text(html_wrapper(svg_text, style), encoding="utf-8")
    if renderer_mode == "native":
        profile_root.mkdir(parents=True, exist_ok=True)
        spec_path = profile_root / f"{plot['id']}.json"
        spec_path.write_text(
            json.dumps({"plot": plot, "style": style}, ensure_ascii=False),
            encoding="utf-8",
        )
        command = [
            sys.executable,
            str(Path(__file__).with_name("native_renderer.py")),
            "--spec",
            str(spec_path),
            "--png",
            str(png_path),
            "--pdf",
            str(pdf_path),
        ]
        completed = None
        for _ in range(12):
            png_path.unlink(missing_ok=True)
            pdf_path.unlink(missing_ok=True)
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                check=False,
            )
            if (
                completed.returncode == 0
                and png_path.is_file()
                and pdf_path.is_file()
            ):
                break
        else:
            assert completed is not None
            raise RuntimeError(
                f"Native rendering failed for {plot['id']}.\n"
                f"Return code: {completed.returncode}\n"
                f"stdout: {completed.stdout[-2000:]}\n"
                f"stderr: {completed.stderr[-2000:]}"
            )
        return [svg_path, html_path, png_path, pdf_path]

    if browser is None:
        raise RuntimeError("The browser renderer was selected without a browser executable.")
    uri = html_path.resolve().as_uri()
    width_px = round(float(style["width_in"]) * int(style["dpi"]))
    height_px = round(float(style["height_in"]) * int(style["dpi"]))

    common = [
        str(browser),
        "--headless=new",
        "--disable-gpu",
        "--disable-crash-reporter",
        "--disable-default-apps",
        "--no-first-run",
        "--hide-scrollbars",
        "--allow-file-access-from-files",
        "--force-color-profile=srgb",
        f"--user-data-dir={profile_root}",
    ]
    run_renderer(
        common
        + [
            f"--window-size={width_px},{height_px}",
            f"--screenshot={png_path}",
            uri,
        ],
        png_path,
        f"PNG {plot['id']}",
    )
    set_png_dpi(png_path, int(style["dpi"]))
    run_renderer(
        common
        + [
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            uri,
        ],
        pdf_path,
        f"PDF {plot['id']}",
    )
    return [svg_path, html_path, png_path, pdf_path]


def clear_generated_figure_artifacts(output_dir: Path) -> None:
    """Remove only files owned by this renderer so disabled plots cannot linger."""
    generated_locations = (
        (output_dir / "figures", {".png", ".pdf"}),
        (output_dir / "render_sources", {".svg", ".html"}),
    )
    for directory, suffixes in generated_locations:
        if not directory.is_dir():
            continue
        for path in directory.rglob("*"):
            if path.is_file() and path.suffix.lower() in suffixes:
                path.unlink()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def series_entry(
    label: str,
    points: list[tuple[float, float]],
    color: str,
    role: str,
    marker: str | None,
    source_figure: str,
    region: str,
    metric: str,
    definition_note: str,
) -> dict:
    return {
        "label": label,
        "points": points,
        "color": color,
        "role": role,
        "marker": marker,
        "source_figure": source_figure,
        "region": region,
        "metric": metric,
        "definition_note": definition_note,
    }


def reference_entries(
    data: dict[str, list[tuple[float, float]]],
    colors: dict[str, str],
    source_figure: str,
    region: str,
    metric: str,
    definition_note: str,
) -> list[dict]:
    missing_colors = sorted(set(data) - set(colors))
    if missing_colors:
        raise ValueError(f"Missing configured colors for: {missing_colors}")
    return [
        series_entry(
            label=name,
            points=data[name],
            color=colors[name],
            role="reference",
            marker=None,
            source_figure=source_figure,
            region=region,
            metric=metric,
            definition_note=definition_note,
        )
        for name in sorted(data)
    ]


def main() -> int:
    args = parse_args()
    config_path = Path(args.config).expanduser().resolve()
    if not config_path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    validate_config_paths_are_relative(config)

    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.project_root
        else discover_project_root(config_path.parent)
    )
    paths = config["paths"]
    simulation_dir = resolve_against_root(
        args.simulation_dir or paths["simulation_dir"], project_root
    )
    reference_root = resolve_against_root(
        args.reference_root or paths["reference_root"], project_root
    )
    output_dir = resolve_against_root(args.output_dir or paths["output_dir"], project_root)

    input_paths = {
        "simulation_summary": simulation_dir / config["simulation_files"]["summary"],
        "simulation_upper_esf": simulation_dir / config["simulation_files"]["upper_esf"],
    }
    input_paths.update(
        {
            key: reference_root / value
            for key, value in config["reference_files"].items()
        }
    )
    missing = [path for path in input_paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "Required input files are missing; no figures were generated:\n  "
            + "\n  ".join(str(path) for path in missing)
        )

    renderer_mode = args.renderer
    if renderer_mode == "auto":
        renderer_mode = "native" if os.name == "nt" else "browser"
    browser = find_browser(args.browser) if renderer_mode == "browser" else None
    renderer_name = browser.name if browser else "native-windows-gdi-vector-pdf"
    columns = config["columns"]
    metrics = config["benchmark_metrics"]
    style = config["style"]

    simulation_rows = read_csv(input_paths["simulation_summary"])
    esf_rows = read_csv(input_paths["simulation_upper_esf"])
    exp4_rows = read_csv(input_paths["experiment_fig4"])
    exp5_rows = read_csv(input_paths["experiment_fig5"])
    exp6_rows = read_csv(input_paths["experiment_fig6"])
    fig13_rows = read_csv(input_paths["benchmark_fig13"])
    fig16_rows = read_csv(input_paths["benchmark_fig16"])
    fig17_rows = read_csv(input_paths["benchmark_fig17"])

    sim_cols = columns["simulation"]
    sim_by_region = defaultdict(list)
    for row in simulation_rows:
        sim_by_region[row[sim_cols["region"]]].append(row)

    def simulation_points(region: str, semantic_column: str) -> list[tuple[float, float]]:
        if region not in sim_by_region:
            raise ValueError(f"Simulation region not found: {region}")
        return sanitize_points(
            sim_by_region[region],
            sim_cols["time"],
            sim_cols[semantic_column],
            f"simulation:{region}:{semantic_column}",
        )

    esf_cols = columns["upper_esf"]
    sim = {
        "domain_total": simulation_points("All", "total"),
        "boxa_free": simulation_points("BoxA", "free_phase"),
        "boxa_dissolved": simulation_points("BoxA", "dissolved"),
        "boxb_free": simulation_points("BoxB", "free_phase"),
        "boxb_dissolved": simulation_points("BoxB", "dissolved"),
        "boxa_esf_total": sanitize_points(
            esf_rows, esf_cols["time"], esf_cols["total"], "simulation:BoxA_upper_ESF:total"
        ),
    }

    exp4_cols = columns["experiment_fig4"]
    exp4 = grouped_points(
        exp4_rows,
        exp4_cols["series"],
        exp4_cols["time"],
        exp4_cols["mass"],
        "experiment:Fig4:BoxA:mobile_gas",
    )
    exp5_cols = columns["experiment_fig5"]
    exp5_boxa_rows = [row for row in exp5_rows if row[exp5_cols["region"]] == "Box A"]
    exp5_boxb_rows = [row for row in exp5_rows if row[exp5_cols["region"]] == "Box B"]
    exp5_boxa = grouped_points(
        exp5_boxa_rows,
        exp5_cols["series"],
        exp5_cols["time"],
        exp5_cols["mass"],
        "experiment:Fig5:BoxA:dissolved",
    )
    exp5_boxb = grouped_points(
        exp5_boxb_rows,
        exp5_cols["series"],
        exp5_cols["time"],
        exp5_cols["mass"],
        "experiment:Fig5:BoxB:dissolved",
    )
    exp6_cols = columns["experiment_fig6"]
    exp6 = grouped_points(
        exp6_rows,
        exp6_cols["series"],
        exp6_cols["time"],
        exp6_cols["mass"],
        "experiment:Fig6:BoxA_upper_ESF:total",
    )

    bench_cols = columns["benchmark"]

    def benchmark_metric(
        rows: list[dict[str, str]], metric: str, context: str
    ) -> dict[str, list[tuple[float, float]]]:
        filtered = [row for row in rows if row[bench_cols["metric"]] == metric]
        return grouped_points(
            filtered,
            bench_cols["series"],
            bench_cols["time"],
            bench_cols["mass"],
            context,
        )

    bench13_total = benchmark_metric(fig13_rows, metrics["total"], "benchmark:Fig13:total")
    bench16_mobile = benchmark_metric(fig16_rows, metrics["mobile"], "benchmark:Fig16:mobile")
    bench16_immobile = benchmark_metric(fig16_rows, metrics["immobile"], "benchmark:Fig16:immobile")
    bench16_dissolved = benchmark_metric(fig16_rows, metrics["dissolved"], "benchmark:Fig16:dissolved")
    bench16_seal = benchmark_metric(fig16_rows, metrics["seal"], "benchmark:Fig16:seal")
    bench17_mobile = benchmark_metric(fig17_rows, metrics["mobile"], "benchmark:Fig17:mobile")
    bench17_immobile = benchmark_metric(fig17_rows, metrics["immobile"], "benchmark:Fig17:immobile")
    bench17_dissolved = benchmark_metric(fig17_rows, metrics["dissolved"], "benchmark:Fig17:dissolved")
    bench16_total_gas = sum_mobile_immobile(
        bench16_mobile, bench16_immobile, "benchmark:Fig16"
    )
    bench17_total_gas = sum_mobile_immobile(
        bench17_mobile, bench17_immobile, "benchmark:Fig17"
    )

    simulation_colors = style["simulation_colors"]
    experiment_colors = style["experiment_colors"]
    benchmark_colors = style["benchmark_colors"]

    user_series = {
        "domain_total": series_entry(
            "This simulation", sim["domain_total"], simulation_colors["total"],
            "simulation", "square", "mass_evolution_summary.csv", "Domain",
            "total_CO2", "Dissolved plus total free-phase CO2."
        ),
        "boxa_free": series_entry(
            "Simulation free-phase total", sim["boxa_free"], simulation_colors["free_phase"],
            "simulation", "square", "mass_evolution_summary.csv", "Box A",
            "total_free_phase_CO2", "Free-phase total; mobile and immobile are not separated."
        ),
        "boxa_dissolved": series_entry(
            "This simulation", sim["boxa_dissolved"], simulation_colors["dissolved"],
            "simulation", "circle", "mass_evolution_summary.csv", "Box A",
            "dissolved_CO2", "Dissolved CO2 in the aqueous phase."
        ),
        "boxb_free": series_entry(
            "Simulation free-phase total", sim["boxb_free"], simulation_colors["free_phase"],
            "simulation", "square", "mass_evolution_summary.csv", "Box B",
            "total_free_phase_CO2", "Free-phase total; mobile and immobile are not separated."
        ),
        "boxb_dissolved": series_entry(
            "This simulation", sim["boxb_dissolved"], simulation_colors["dissolved"],
            "simulation", "circle", "mass_evolution_summary.csv", "Box B",
            "dissolved_CO2", "Dissolved CO2 in the aqueous phase."
        ),
        "boxa_esf_total": series_entry(
            "This simulation", sim["boxa_esf_total"], simulation_colors["total"],
            "simulation", "square", "BoxA_upper_ESF_mass_evolution.csv", "Box A upper ESF",
            "total_CO2_in_ESF", "Total CO2 in ROESF cells inside Box A."
        ),
    }

    benchmark_boxa_free = dict(user_series["boxa_free"])
    benchmark_boxa_free["label"] = "This simulation"
    benchmark_boxb_free = dict(user_series["boxb_free"])
    benchmark_boxb_free["label"] = "This simulation"

    plots_by_id = {
        "exp_boxa_free_vs_fig4_mobile": {
            "user": user_series["boxa_free"],
            "references": reference_entries(
                exp4, experiment_colors, "Experimental Fig. 4", "Box A",
                "mobile_gaseous_CO2", "Experimental mobile gaseous CO2 only."
            ),
        },
        "exp_boxa_dissolved_vs_fig5": {
            "user": user_series["boxa_dissolved"],
            "references": reference_entries(
                exp5_boxa, experiment_colors, "Experimental Fig. 5", "Box A",
                "dissolved_CO2", "Experimental dissolved CO2 estimate."
            ),
        },
        "exp_boxb_dissolved_vs_fig5": {
            "user": user_series["boxb_dissolved"],
            "references": reference_entries(
                exp5_boxb, experiment_colors, "Experimental Fig. 5", "Box B",
                "dissolved_CO2", "Experimental dissolved CO2 estimate."
            ),
        },
        "exp_boxa_esf_total_vs_fig6": {
            "user": user_series["boxa_esf_total"],
            "references": reference_entries(
                exp6, experiment_colors, "Experimental Fig. 6", "Box A upper ESF",
                "total_CO2_in_ESF", "Experimental CO2 mass in the upper ESF/seal."
            ),
        },
        "bench_domain_total_vs_fig13": {
            "user": user_series["domain_total"],
            "references": reference_entries(
                bench13_total, benchmark_colors, "Benchmark Fig. 13", "Domain",
                "total_CO2", "Benchmark total CO2 mass."
            ),
        },
        "bench_boxa_free_vs_fig16_total_gas": {
            "user": benchmark_boxa_free,
            "references": reference_entries(
                bench16_total_gas, benchmark_colors, "Benchmark Fig. 16", "Box A",
                "mobile_plus_immobile_gaseous_CO2",
                "Mobile and immobile gaseous CO2 summed after interpolation within overlap."
            ),
        },
        "bench_boxa_free_vs_fig16_mobile": {
            "user": benchmark_boxa_free,
            "references": reference_entries(
                bench16_mobile, benchmark_colors, "Benchmark Fig. 16", "Box A",
                "mobile_gaseous_CO2",
                "Benchmark mobile gas only; simulation markers remain total free-phase CO2."
            ),
        },
        "bench_boxa_dissolved_vs_fig16": {
            "user": user_series["boxa_dissolved"],
            "references": reference_entries(
                bench16_dissolved, benchmark_colors, "Benchmark Fig. 16", "Box A",
                "dissolved_CO2", "Benchmark dissolved CO2."
            ),
        },
        "bench_boxa_esf_total_vs_fig16_seal": {
            "user": user_series["boxa_esf_total"],
            "references": reference_entries(
                bench16_seal, benchmark_colors, "Benchmark Fig. 16", "Box A seal facies",
                "CO2_in_seal_facies",
                "Benchmark seal-facies CO2; geometry is close but not guaranteed identical to ROESF selection."
            ),
        },
        "bench_boxb_free_vs_fig17_total_gas": {
            "user": benchmark_boxb_free,
            "references": reference_entries(
                bench17_total_gas, benchmark_colors, "Benchmark Fig. 17", "Box B",
                "mobile_plus_immobile_gaseous_CO2",
                "Mobile and immobile gaseous CO2 summed after interpolation within overlap."
            ),
        },
        "bench_boxb_free_vs_fig17_mobile": {
            "user": benchmark_boxb_free,
            "references": reference_entries(
                bench17_mobile, benchmark_colors, "Benchmark Fig. 17", "Box B",
                "mobile_gaseous_CO2",
                "Benchmark mobile gas only; simulation markers remain total free-phase CO2."
            ),
        },
        "bench_boxb_dissolved_vs_fig17": {
            "user": user_series["boxb_dissolved"],
            "references": reference_entries(
                bench17_dissolved, benchmark_colors, "Benchmark Fig. 17", "Box B",
                "dissolved_CO2", "Benchmark dissolved CO2."
            ),
        },
    }

    plots = []
    for figure_config in config["figures"]:
        if not figure_config.get("enabled", True):
            continue
        figure_id = figure_config["id"]
        if figure_id not in plots_by_id:
            raise ValueError(f"Unknown configured figure id: {figure_id}")
        plot = dict(plots_by_id[figure_id])
        plot.update(figure_config)
        plots.append(plot)
    if not plots:
        raise ValueError("No figures are enabled in the configuration.")
    expected_figure_count = len(plots)

    output_dir.mkdir(parents=True, exist_ok=True)
    clear_generated_figure_artifacts(output_dir)
    data_dir = output_dir / "data"

    simulation_standard = []
    for key, entry in user_series.items():
        for time_h, mass_g in entry["points"]:
            simulation_standard.append(
                {
                    "series_id": key,
                    "source_category": "simulation",
                    "source_file": entry["source_figure"],
                    "series": "This simulation",
                    "region": entry["region"],
                    "metric": entry["metric"],
                    "time_h": f"{time_h:.12g}",
                    "mass_g": f"{mass_g:.12g}",
                    "definition_note": entry["definition_note"],
                }
            )
    standard_fields = [
        "series_id", "source_category", "source_file", "series", "region",
        "metric", "time_h", "mass_g", "definition_note"
    ]
    simulation_table = data_dir / "simulation_comparison_long.csv"
    write_rows(simulation_table, standard_fields, simulation_standard)

    experimental_standard = []
    experiment_sets = [
        ("fig4_boxa_mobile", exp4, "Experimental Fig. 4", "Box A", "mobile_gaseous_CO2"),
        ("fig5_boxa_dissolved", exp5_boxa, "Experimental Fig. 5", "Box A", "dissolved_CO2"),
        ("fig5_boxb_dissolved", exp5_boxb, "Experimental Fig. 5", "Box B", "dissolved_CO2"),
        ("fig6_boxa_esf_total", exp6, "Experimental Fig. 6", "Box A upper ESF", "total_CO2_in_ESF"),
    ]
    for series_id, dataset, source, region, metric in experiment_sets:
        for name, points in dataset.items():
            for time_h, mass_g in points:
                experimental_standard.append(
                    {
                        "series_id": series_id,
                        "source_category": "experiment",
                        "source_file": source,
                        "series": name,
                        "region": region,
                        "metric": metric,
                        "time_h": f"{time_h:.12g}",
                        "mass_g": f"{mass_g:.12g}",
                        "definition_note": "Reference curve; plotted without markers.",
                    }
                )
    experiment_table = data_dir / "experimental_reference_long.csv"
    write_rows(experiment_table, standard_fields, experimental_standard)

    benchmark_standard = []
    benchmark_sets = [
        ("fig13_total", bench13_total, "Benchmark Fig. 13", "Domain", "total_CO2"),
        ("fig16_mobile", bench16_mobile, "Benchmark Fig. 16", "Box A", "mobile_gaseous_CO2"),
        ("fig16_immobile", bench16_immobile, "Benchmark Fig. 16", "Box A", "immobile_gaseous_CO2"),
        ("fig16_dissolved", bench16_dissolved, "Benchmark Fig. 16", "Box A", "dissolved_CO2"),
        ("fig16_seal", bench16_seal, "Benchmark Fig. 16", "Box A seal facies", "CO2_in_seal_facies"),
        ("fig17_mobile", bench17_mobile, "Benchmark Fig. 17", "Box B", "mobile_gaseous_CO2"),
        ("fig17_immobile", bench17_immobile, "Benchmark Fig. 17", "Box B", "immobile_gaseous_CO2"),
        ("fig17_dissolved", bench17_dissolved, "Benchmark Fig. 17", "Box B", "dissolved_CO2"),
    ]
    for series_id, dataset, source, region, metric in benchmark_sets:
        for name, points in dataset.items():
            for time_h, mass_g in points:
                benchmark_standard.append(
                    {
                        "series_id": series_id,
                        "source_category": "benchmark",
                        "source_file": source,
                        "series": name,
                        "region": region,
                        "metric": metric,
                        "time_h": f"{time_h:.12g}",
                        "mass_g": f"{mass_g:.12g}",
                        "definition_note": "Published benchmark curve recovered from the PDF vector path.",
                    }
                )
    benchmark_table = data_dir / "benchmark_reference_long.csv"
    write_rows(benchmark_table, standard_fields, benchmark_standard)

    total_gas_standard = []
    for source, region, dataset in (
        ("Benchmark Fig. 16", "Box A", bench16_total_gas),
        ("Benchmark Fig. 17", "Box B", bench17_total_gas),
    ):
        for name, points in dataset.items():
            for time_h, mass_g in points:
                total_gas_standard.append(
                    {
                        "source_file": source,
                        "series": name,
                        "region": region,
                        "metric": "mobile_plus_immobile_gaseous_CO2",
                        "time_h": f"{time_h:.12g}",
                        "mass_g": f"{mass_g:.12g}",
                        "calculation": "linear interpolation within common time overlap, then mobile + immobile",
                    }
                )
    total_gas_table = data_dir / "benchmark_total_gas_interpolated.csv"
    write_rows(
        total_gas_table,
        ["source_file", "series", "region", "metric", "time_h", "mass_g", "calculation"],
        total_gas_standard,
    )

    plot_data = []
    for plot in plots:
        for entry in [plot["user"]] + plot["references"]:
            for time_h, mass_g in entry["points"]:
                plot_data.append(
                    {
                        "figure_id": plot["id"],
                        "category": plot["category"],
                        "role": entry["role"],
                        "source_figure": entry["source_figure"],
                        "series": entry["label"],
                        "region": entry["region"],
                        "metric": entry["metric"],
                        "time_h": f"{time_h:.12g}",
                        "mass_g": f"{mass_g:.12g}",
                        "marker_shown": str(entry["role"] == "simulation").lower(),
                        "definition_note": entry["definition_note"],
                    }
                )
    plot_table = data_dir / "comparison_plot_data_long.csv"
    write_rows(
        plot_table,
        [
            "figure_id", "category", "role", "source_figure", "series", "region",
            "metric", "time_h", "mass_g", "marker_shown", "definition_note"
        ],
        plot_data,
    )

    generated_files = [
        simulation_table, experiment_table, benchmark_table, total_gas_table, plot_table
    ]
    profile_root = output_dir / ".browser_profile"
    if profile_root.exists():
        shutil.rmtree(profile_root)
    try:
        for index, plot in enumerate(plots, start=1):
            print(f"[{index:02d}/{expected_figure_count:02d}] Rendering {plot['filename']}")
            generated_files.extend(
                render_plot(plot, style, browser, renderer_mode, output_dir, profile_root)
            )
    finally:
        if profile_root.exists():
            shutil.rmtree(profile_root, ignore_errors=True)

    expected_width = round(float(style["width_in"]) * int(style["dpi"]))
    expected_height = round(float(style["height_in"]) * int(style["dpi"]))
    expected_ppm = round(int(style["dpi"]) / 0.0254)
    png_paths = sorted((output_dir / "figures").rglob("*.png"))
    pdf_paths = sorted((output_dir / "figures").rglob("*.pdf"))
    png_checks = []
    for path in png_paths:
        metadata = png_metadata(path)
        metadata["path"] = portable_path(path, project_root)
        metadata["valid_dimensions"] = (
            metadata["width_px"] == expected_width
            and metadata["height_px"] == expected_height
        )
        metadata["valid_600_dpi_metadata"] = (
            metadata["x_pixels_per_meter"] == expected_ppm
            and metadata["y_pixels_per_meter"] == expected_ppm
            and metadata["unit_is_meter"]
        )
        png_checks.append(metadata)
    pdf_checks = [
        {
            "path": portable_path(path, project_root),
            "valid_pdf_header": path.read_bytes()[:5] == b"%PDF-",
            "size_bytes": path.stat().st_size,
        }
        for path in pdf_paths
    ]
    benchmark_plots = [plot for plot in plots if plot["category"] == "benchmark"]
    benchmark_legend_layouts_valid = all(
        int(plot["legend_columns"]) == 5
        and 1 + len(plot["references"]) == 10
        and plot["user"]["label"] == "This simulation"
        for plot in benchmark_plots
    )
    mobile_only_ids = {
        "bench_boxa_free_vs_fig16_mobile",
        "bench_boxb_free_vs_fig17_mobile",
    }
    mobile_only_plots_disabled = not any(
        plot["id"] in mobile_only_ids for plot in plots
    )

    validation = {
        "status": "pass",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "config_has_only_relative_paths": True,
        "enabled_figure_count": len(plots),
        "png_count": len(png_paths),
        "pdf_count": len(pdf_paths),
        "simulation_standard_rows": len(simulation_standard),
        "experimental_standard_rows": len(experimental_standard),
        "benchmark_standard_rows": len(benchmark_standard),
        "benchmark_total_gas_rows": len(total_gas_standard),
        "comparison_plot_rows": len(plot_data),
        "all_reference_series_line_only": all(
            row["marker_shown"] == "false" for row in plot_data if row["role"] == "reference"
        ),
        "all_simulation_series_have_markers": all(
            row["marker_shown"] == "true" for row in plot_data if row["role"] == "simulation"
        ),
        "benchmark_legend_layouts_valid": benchmark_legend_layouts_valid,
        "mobile_only_plots_disabled": mobile_only_plots_disabled,
        "png_checks": png_checks,
        "pdf_checks": pdf_checks,
    }
    if not (
        len(png_paths) == expected_figure_count
        and len(pdf_paths) == expected_figure_count
        and benchmark_legend_layouts_valid
        and mobile_only_plots_disabled
        and all(item["valid_dimensions"] and item["valid_600_dpi_metadata"] for item in png_checks)
        and all(item["valid_pdf_header"] and item["size_bytes"] > 1000 for item in pdf_checks)
    ):
        validation["status"] = "fail"
    validation_path = output_dir / "validation_report.json"
    validation_path.write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    generated_files.append(validation_path)
    if validation["status"] != "pass":
        raise RuntimeError(f"Output validation failed; see {validation_path}")

    manifest = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "config": portable_path(config_path, project_root),
        "renderer": renderer_name,
        "inputs": [
            {
                "id": key,
                "path": portable_path(path, project_root),
                "size_bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for key, path in sorted(input_paths.items())
        ],
        "outputs": [
            {
                "path": portable_path(path, project_root),
                "size_bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for path in sorted(set(generated_files))
        ],
        "notes": [
            "All paths are stored relative to the project root when possible.",
            "Simulation points use line plus open markers; all reference series are line-only.",
            "Benchmark total gas is mobile plus immobile after interpolation over common time support.",
            "Mobile-only benchmark sensitivity plots are disabled and are not part of the final output.",
        ],
    }
    manifest_path = output_dir / "source_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Completed: {len(pdf_paths)} PDF and {len(png_paths)} PNG figures")
    print(f"Output directory: {output_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise
