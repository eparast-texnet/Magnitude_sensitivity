"""Matplotlib plan-view figure: map, stations, outline, scale bar, midpoint sections.

The figure shows local magnitude, Ml = (Mw - 0.09) / 0.91: the grids and colour
limits arrive as Mw and are converted here, for drawing only. Catalog events
arrive already in Ml.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import io
import math

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as path_effects
import matplotlib.pyplot as plt
from matplotlib.ticker import FormatStrFormatter
import numpy as np

from .layers import CONTOUR_STEP_ML, mw_to_ml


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


def _contour_levels(vmin, vmax, step=CONTOUR_STEP_ML):
    """Whole steps of `step` inside the colour limits, e.g. -0.4, -0.2, 0.0, 0.2."""
    start = math.ceil((float(vmin) - 1e-9) / step) * step
    stop = math.floor((float(vmax) + 1e-9) / step) * step
    if not (np.isfinite(start) and np.isfinite(stop)) or stop < start - 1e-9:
        return np.array([])
    count = int(round((stop - start) / step)) + 1
    return np.round(start + step * np.arange(count), 2)


def _add_contours(ax, x_plot, y_plot, field, vmin, vmax):
    """Labelled black contour lines on the magnitude colours, every 0.2 Ml."""
    field = np.ma.masked_invalid(np.asarray(field, dtype=float))
    if field.ndim != 2 or min(field.shape) < 2 or field.count() < 4:
        return
    levels = _contour_levels(vmin, vmax)
    finite = field.compressed()
    levels = levels[(levels >= finite.min()) & (levels <= finite.max())]
    if len(levels) == 0:
        return
    lines = ax.contour(x_plot, y_plot, field, levels=levels, colors="black",
                       linewidths=0.55, zorder=4)
    ax.clabel(lines, inline=True, fontsize=7, fmt="%.1f")


def _event_sizes(magnitude):
    """Marker areas: a larger magnitude gets a larger circle; one magnitude, one size."""
    magnitude = np.asarray(magnitude, dtype=float)
    low, high = float(np.min(magnitude)), float(np.max(magnitude))
    if high - low < 1e-6:
        return np.full(magnitude.shape, 70.0)
    return 24.0 + (magnitude - low) / (high - low) * 210.0


def _draw_events(ax, events_xy, vmin, vmax):
    """Catalog events as circles coloured on the map's Ml scale."""
    if events_xy is None:
        return
    x_value, y_value, magnitude = events_xy
    order = np.argsort(magnitude)   # large events on top
    ax.scatter(
        np.asarray(x_value)[order], np.asarray(y_value)[order], c=np.asarray(magnitude)[order],
        s=_event_sizes(magnitude)[order], cmap="jet", vmin=vmin, vmax=vmax, marker="o",
        edgecolors="black", linewidths=0.45, zorder=8,
    )


def _plain_text(text):
    """Text drawn as typed: a "$" would otherwise start matplotlib math."""
    return str(text).replace("$", r"\$")


def _draw_overlays(ax, overlays):
    """Shapefile layers on top of the map, with a legend of their labels.

    The axis limits are kept, so a layer reaching beyond the map does not zoom it out.
    """
    if not overlays:
        return
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    x_low, x_high = sorted(xlim)
    y_low, y_high = sorted(ylim)

    def on_map(xy):
        return (xy[:, 0].max() >= x_low and xy[:, 0].min() <= x_high
                and xy[:, 1].max() >= y_low and xy[:, 1].min() <= y_high)

    handles = []
    for item in overlays:
        # A layer with nothing on this map gets no legend entry.
        if not any(on_map(line) for line in item["lines"]) and not (
                len(item["points"]) and on_map(item["points"])):
            continue
        color = item["color"]
        for line in item["lines"]:
            plotted, = ax.plot(line[:, 0], line[:, 1], color=color, lw=1.6, zorder=7,
                               solid_capstyle="round")
            plotted.set_path_effects([path_effects.Stroke(linewidth=3.6, foreground="white"),
                                      path_effects.Normal()])
        if len(item["points"]):
            ax.scatter(item["points"][:, 0], item["points"][:, 1], s=22, c=color, marker="o",
                       linewidths=0.4, edgecolors="white", zorder=8)
        handle, = ax.plot(
            [], [], color=color,
            lw=1.6 if item["lines"] else 0,
            linestyle="-" if item["lines"] else "None",
            marker="o" if len(item["points"]) else None, markersize=5,
            label=_plain_text(item["label"]),
        )
        handles.append(handle)
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)
    if not handles:
        return
    legend = ax.legend(handles=handles, loc="upper left", framealpha=0.94, fontsize=8,
                       borderpad=0.45, handlelength=1.8)
    legend.set_zorder(12)
    for text in legend.get_texts():
        text.set_fontweight("bold")


def _draw_plan(ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
               xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
               equal_aspect=True, contours=False, events_xy=None, overlays=None):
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
    if contours:
        _add_contours(ax, x_plot, y_plot, combo, vmin, vmax)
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
    _draw_events(ax, events_xy, vmin, vmax)
    _style(ax, xlabel, ylabel, title, equal_aspect=equal_aspect)
    _add_map_furniture(ax, geographic)
    _draw_overlays(ax, overlays)
    return image


def _section_axes(fig, x_plot, y_plot):
    """Plan view, north–south slice on the right, east–west slice underneath."""
    x_span = 7.2
    x_range = max(float(np.nanmax(x_plot) - np.nanmin(x_plot)), 1e-9)
    y_range = max(float(np.nanmax(y_plot) - np.nanmin(y_plot)), 1e-9)
    y_span = float(np.clip(x_span * (y_range / x_range), 4.2, 8.2))
    ns_w, ew_h, cbar_w = 2.15, 2.05, 0.42
    # The right margin holds the colorbar's tick labels and its "Ml" label.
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
    return ax, ax_ns, ax_ew, cax, corner


def _draw_midpoint_sections(ax, ax_ew, ax_ns, sections, vmin, vmax, alpha, xlabel, contours=False):
    """Slices through the middle. Depth increases away from the plan view."""
    sec = dict(cmap="jet", vmin=vmin, vmax=vmax, shading="auto", alpha=alpha)
    ns = np.asarray(sections["ns"]).T
    ax_ew.pcolor(sections["x_line"], sections["z_km"], sections["ew"], **sec)
    ax_ns.pcolor(sections["z_km"], sections["y_line"], ns, **sec)
    if contours:
        _add_contours(ax_ew, sections["x_line"], sections["z_km"], sections["ew"], vmin, vmax)
        _add_contours(ax_ns, sections["z_km"], sections["y_line"], ns, vmin, vmax)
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


def _style_colorbar(cbar):
    cbar.set_label("Ml", fontsize=11, fontweight="bold", labelpad=8)
    cbar.ax.yaxis.set_major_formatter(FormatStrFormatter("%.2f"))
    cbar.ax.tick_params(labelsize=9, pad=3)
    for tick in cbar.ax.get_yticklabels():
        tick.set_fontweight("bold")


def _axes_below(fig, ax, height_in):
    """New axes just under `ax` and its tick and axis labels, as wide as half the figure.

    It may reach below the figure's edge; the figure is saved with a tight bounding
    box, which takes it in.
    """
    fig.canvas.draw()
    label_box = ax.get_tightbbox(fig.canvas.get_renderer()).transformed(fig.transFigure.inverted())
    height = height_in / fig.get_figheight()
    gap = 0.15 / fig.get_figheight()
    left = ax.get_position().x0
    return fig.add_axes((left, label_box.y0 - gap - height, 0.5, height))


def _draw_parameter_table(ax, rows):
    """The run's parameters, drawn on the saved figure only."""
    ax.axis("off")
    table = ax.table(cellText=rows, colLabels=["Parameter", "Value"], loc="center", cellLoc="left")
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.28)
    for (row, _col), cell in table.get_celld().items():
        cell.set_edgecolor("#1c2830")
        cell.set_linewidth(0.45)
        cell.set_facecolor("white")
        cell.get_text().set_color("#1c2830")
        if row == 0:
            cell.get_text().set_fontweight("bold")


def _plan_figure(combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                 xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                 sections=None, contours=False, events_xy=None, overlays=None,
                 parameter_rows=None):
    # Everything arrives in Mw except the events; the figure is drawn in Ml.
    combo = mw_to_ml(combo)
    vmin = float(mw_to_ml(vmin))
    vmax = float(mw_to_ml(vmax))
    if sections:
        sections = dict(sections, ew=mw_to_ml(sections["ew"]), ns=mw_to_ml(sections["ns"]))
    if not sections:
        fig, ax = plt.subplots(figsize=(8, 7))
        image = _draw_plan(
            ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
            title, box, rings, geographic, alpha, sta_names=sta_names,
            contours=contours, events_xy=events_xy, overlays=overlays,
        )
        cbar = fig.colorbar(image, ax=ax, fraction=0.046, pad=0.03, extend="both")
        _style_colorbar(cbar)
        fig.tight_layout()
        if parameter_rows:
            _draw_parameter_table(_axes_below(fig, ax, height_in=1.75), parameter_rows)
        return fig
    fig = plt.figure()
    ax, ax_ns, ax_ew, cax, corner = _section_axes(fig, x_plot, y_plot)
    image = _draw_plan(
        ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        "", box, rings, geographic, alpha, sta_names=sta_names, equal_aspect=False,
        contours=contours, events_xy=events_xy, overlays=overlays,
    )
    _draw_midpoint_sections(ax, ax_ew, ax_ns, sections, vmin, vmax, alpha, xlabel, contours=contours)
    cbar = fig.colorbar(image, cax=cax, extend="both")
    _style_colorbar(cbar)
    fig.suptitle(title, fontsize=13, fontweight="bold")
    if parameter_rows:
        _draw_parameter_table(corner, parameter_rows)
    return fig


def render_plan_file(path_png, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                     xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                     dpi=130, sections=None, contours=False, events_xy=None, overlays=None):
    fig = _plan_figure(
        combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        title, box, rings, geographic, alpha, sta_names=sta_names, sections=sections,
        contours=contours, events_xy=events_xy, overlays=overlays,
    )
    fig.savefig(path_png, dpi=dpi, bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)


def render_plan_bytes(combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                      xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                      dpi=1200, sections=None, contours=False, events_xy=None, overlays=None,
                      parameter_rows=None):
    fig = _plan_figure(
        combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        title, box, rings, geographic, alpha, sta_names=sta_names, sections=sections,
        contours=contours, events_xy=events_xy, overlays=overlays, parameter_rows=parameter_rows,
    )
    buffer = io.BytesIO()
    fig.savefig(buffer, dpi=dpi, format="png", bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)
    return buffer.getvalue()
