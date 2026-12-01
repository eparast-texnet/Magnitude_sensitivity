"""Matplotlib plan-view figure: map, stations, outline, scale bar, midpoint sections.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import io
import math

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as path_effects
import matplotlib.pyplot as plt
import numpy as np


def _style(ax, xlabel, ylabel, title, equal_aspect=True):
    ax.set_xlabel(xlabel, fontsize=12, fontweight="bold")
    ax.set_ylabel(ylabel, fontsize=12, fontweight="bold")
    ax.set_title(title, fontsize=12, fontweight="bold")
    ax.tick_params(labelsize=10)
    for tick in ax.get_xticklabels() + ax.get_yticklabels():
        tick.set_fontweight("bold")
    if equal_aspect:
        ax.set_aspect("equal", adjustable="box")


def add_basemap(ax):
    import contextily as ctx

    providers = [
        getattr(getattr(ctx.providers, "Esri", None), "WorldImagery", None),
        getattr(getattr(ctx.providers, "OpenStreetMap", None), "Mapnik", None),
    ]
    last_err = None
    for source in providers:
        if source is None:
            continue
        try:
            ctx.add_basemap(ax, crs="EPSG:4326", source=source, attribution_size=6)
            return
        except Exception as err:
            last_err = err
    raise RuntimeError(str(last_err))


def _nice_km(span_km):
    target = max(float(span_km) / 5.0, 1e-6)
    power = 10 ** math.floor(math.log10(target))
    for factor in (1, 2, 5, 10):
        if factor * power >= target * 0.6:
            return float(factor * power)
    return float(10 * power)


def _add_map_furniture(ax, geographic):
    """North arrow and a round scale bar, in kilometres."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    span_x = abs(x1 - x0)
    span_y = abs(y1 - y0)
    if span_x <= 0 or span_y <= 0:
        return
    if geographic:
        lat = 0.5 * (y0 + y1)
        metres_per_deg = 111320.0 * max(math.cos(math.radians(lat)), 0.05)
        span_km = span_x * metres_per_deg / 1000.0

        def km_to_data(km):
            return km * 1000.0 / metres_per_deg
    else:
        span_km = span_x

        def km_to_data(km):
            return km
    bar_km = _nice_km(span_km)
    bar = km_to_data(bar_km)
    x_sign = 1.0 if x1 >= x0 else -1.0
    left = min(x0, x1) + 0.08 * span_x
    bottom = min(y0, y1) + 0.07 * span_y
    right = left + x_sign * bar
    tick = 0.012 * span_y
    ax.plot([left, right], [bottom, bottom], color="black", lw=2.2, solid_capstyle="butt", zorder=9, clip_on=False)
    ax.plot([left, left], [bottom - tick, bottom + tick], color="black", lw=1.3, zorder=9, clip_on=False)
    ax.plot([right, right], [bottom - tick, bottom + tick], color="black", lw=1.3, zorder=9, clip_on=False)
    label = f"{bar_km:g} km"
    ax.text(
        (left + right) / 2.0, bottom + 0.018 * span_y, label,
        ha="center", va="bottom", fontsize=9, fontweight="bold", color="black", zorder=9,
    )
    ax.annotate(
        "", xy=(0.94, 0.18), xytext=(0.94, 0.06),
        xycoords="axes fraction", textcoords="axes fraction",
        arrowprops=dict(arrowstyle="-|>", color="black", lw=1.6, mutation_scale=14),
        zorder=9,
    )
    ax.text(0.94, 0.19, "N", transform=ax.transAxes, ha="center", va="bottom", fontsize=12, fontweight="bold", zorder=9)


def _draw_plan(ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
               xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
               equal_aspect=True):
    if geographic:
        ax.set_xlim(float(np.nanmin(x_plot)), float(np.nanmax(x_plot)))
        ax.set_ylim(float(np.nanmin(y_plot)), float(np.nanmax(y_plot)))
        try:
            add_basemap(ax)
        except Exception as err:
            ax.text(
                0.02, 0.98, f"Background map unavailable ({err})",
                transform=ax.transAxes, va="top", fontsize=8, color="0.2",
            )
    image = ax.pcolor(
        x_plot, y_plot, combo, cmap="jet", vmin=vmin, vmax=vmax,
        shading="auto", alpha=alpha, zorder=2,
    )
    if rings:
        for ring in rings:
            ax.plot(ring[:, 0], ring[:, 1], color="black", lw=0.6, zorder=4)
    elif box is not None:
        ax.plot(box[:, 0], box[:, 1], color="black", lw=1.0, zorder=4)
    ax.scatter(sta_x, sta_y, c="black", marker="v", s=28, linewidths=0.3, zorder=6)
    if sta_names is not None:
        for x_value, y_value, name in zip(sta_x, sta_y, sta_names):
            text = str(name).strip()
            if not text or text.lower() == "nan":
                continue
            if not (np.isfinite(x_value) and np.isfinite(y_value)):
                continue
            note = ax.annotate(
                text, (float(x_value), float(y_value)),
                textcoords="offset points", xytext=(7, 6),
                fontsize=9, fontweight="bold", color="black", zorder=10, clip_on=False,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.9),
            )
            note.set_path_effects([path_effects.withStroke(linewidth=2.5, foreground="white")])
    _style(ax, xlabel, ylabel, title, equal_aspect=equal_aspect)
    _add_map_furniture(ax, geographic)
    return image


def _section_axes(fig, x_plot, y_plot):
    """Plan view, north–south slice on the right, east–west slice underneath."""
    x_span = 7.2
    x_range = max(float(np.nanmax(x_plot) - np.nanmin(x_plot)), 1e-9)
    y_range = max(float(np.nanmax(y_plot) - np.nanmin(y_plot)), 1e-9)
    y_span = float(np.clip(x_span * (y_range / x_range), 4.2, 8.2))
    ns_w, ew_h, cbar_w = 2.15, 2.05, 0.42
    # The right margin holds the colorbar's tick labels and its "Mw" label.
    left, right, bottom, top = 0.07, 0.91, 0.07, 0.90
    fig.set_size_inches(
        (x_span + ns_w + cbar_w) / (right - left),
        (y_span + ew_h) / (top - bottom),
    )
    grid = fig.add_gridspec(
        2, 3,
        width_ratios=[x_span, ns_w, cbar_w],
        height_ratios=[y_span, ew_h],
        left=left, right=right, bottom=bottom, top=top,
        wspace=0.08, hspace=0.16,
    )
    ax = fig.add_subplot(grid[0, 0])
    ax_ns = fig.add_subplot(grid[0, 1])
    ax_ew = fig.add_subplot(grid[1, 0])
    cax = fig.add_subplot(grid[:, 2])
    corner = fig.add_subplot(grid[1, 1])
    corner.axis("off")
    return ax, ax_ns, ax_ew, cax


def _draw_midpoint_sections(ax, ax_ew, ax_ns, sections, vmin, vmax, alpha, xlabel):
    """Slices through the middle. Depth increases away from the plan view."""
    sec = dict(cmap="jet", vmin=vmin, vmax=vmax, shading="auto", alpha=alpha)
    ax_ew.pcolor(sections["x_line"], sections["z_km"], sections["ew"], **sec)
    ax_ns.pcolor(sections["z_km"], sections["y_line"], np.asarray(sections["ns"]).T, **sec)
    z_deep = float(np.max(sections["z_km"]))
    z_shallow = float(np.min(sections["z_km"]))
    ax.axvline(sections["x_cut"], color="black", ls="--", lw=0.9, zorder=5)
    ax.axhline(sections["y_cut"], color="black", ls="--", lw=0.9, zorder=5)
    ax_ew.set_xlim(ax.get_xlim())
    ax_ew.set_ylim(z_deep, z_shallow)
    ax_ns.set_ylim(ax.get_ylim())
    ax_ns.set_xlim(z_shallow, z_deep)
    z_line = float(sections["plan_depth_km"])
    ax_ew.axhline(z_line, color="black", ls="--", lw=0.8, zorder=3)
    ax_ns.axvline(z_line, color="black", ls="--", lw=0.8, zorder=3)
    ax_ew.set_xlabel(xlabel, fontsize=11, fontweight="bold")
    ax_ew.set_ylabel("Depth (km)", fontsize=11, fontweight="bold")
    ax_ns.set_xlabel("Depth (km)", fontsize=11, fontweight="bold")
    ax_ew.set_title("E–W midpoint", fontsize=11, fontweight="bold", pad=2)
    ax_ns.set_title("N–S midpoint", fontsize=11, fontweight="bold")
    ax.tick_params(labelbottom=False)
    ax.set_xlabel("")
    ax_ns.tick_params(labelleft=False)
    for axis in (ax_ew, ax_ns):
        axis.tick_params(labelsize=9)
        for tick in axis.get_xticklabels() + axis.get_yticklabels():
            tick.set_fontweight("bold")
        axis.set_facecolor("white")


def _plan_figure(combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                 xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                 sections=None):
    if not sections:
        fig, ax = plt.subplots(figsize=(8, 7))
        image = _draw_plan(
            ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
            title, box, rings, geographic, alpha, sta_names=sta_names,
        )
        cbar = fig.colorbar(image, ax=ax, fraction=0.046, pad=0.02, extend="both")
        cbar.set_label("Mw", fontsize=11, fontweight="bold")
        fig.tight_layout()
        return fig
    fig = plt.figure()
    ax, ax_ns, ax_ew, cax = _section_axes(fig, x_plot, y_plot)
    image = _draw_plan(
        ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        "", box, rings, geographic, alpha, sta_names=sta_names, equal_aspect=False,
    )
    _draw_midpoint_sections(ax, ax_ew, ax_ns, sections, vmin, vmax, alpha, xlabel)
    cbar = fig.colorbar(image, cax=cax, extend="both")
    cbar.set_label("Mw", fontsize=11, fontweight="bold")
    fig.suptitle(title, fontsize=13, fontweight="bold")
    return fig


def render_plan_file(path_png, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                     xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                     dpi=130, sections=None):
    fig = _plan_figure(
        combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        title, box, rings, geographic, alpha, sta_names=sta_names, sections=sections,
    )
    fig.savefig(path_png, dpi=dpi)
    plt.close(fig)


def render_plan_bytes(combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                      xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                      dpi=1200, sections=None):
    fig = _plan_figure(
        combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        title, box, rings, geographic, alpha, sta_names=sta_names, sections=sections,
    )
    buffer = io.BytesIO()
    fig.savefig(buffer, dpi=dpi, format="png")
    plt.close(fig)
    return buffer.getvalue()
