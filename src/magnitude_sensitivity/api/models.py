"""Request bodies of the JSON API.

The models check the shape of a request (an object where an object belongs, a
list of points where points belong) and document the API. They do not convert
anything: every field uses strict types and the services receive exactly the
values that were sent, so the calculations see the same input as before. Each
service still parses and checks its own numbers.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

from typing import Annotated, Any, Union

from pydantic import (
    BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator,
)

# A form value: number, text, true/false or null. The services read each with their own parser.
Scalar = Union[StrictBool, StrictInt, StrictFloat, StrictStr, None]
# A value that must be present when its key is sent: a number, or text holding one.
NumberLike = Union[StrictBool, StrictInt, StrictFloat, StrictStr]
# A point is [x, y] (metres) or [lon, lat] (degrees). Extra entries are passed on.
Point = Annotated[list[NumberLike], Field(min_length=2)]
# A grid of rows sent back by the page (up to 25,000 cells). Only the rows are
# checked here: checking every cell costs more than the calculation it feeds,
# and the service's own numpy conversion rejects a cell that is not a number.
Grid = list[list[Any]]
# 3D views: true adds every preset isosurface level ("shells") to the response.
Shells = Annotated[Union[StrictBool, None], Field(description="Also send the nested isosurfaces.")]


class _Request(BaseModel):
    # Fields the models do not list are passed on unchanged.
    model_config = ConfigDict(extra="allow")


class ShapefilePart(_Request):
    name: Scalar = None
    b64: Union[StrictStr, None] = Field(None, description="File contents, base64.")


class Weight(_Request):
    """One Gaussian weighting center: x/y in metres, or lon/lat on the map."""
    x: NumberLike = None
    y: NumberLike = None
    lon: NumberLike = None
    lat: NumberLike = None
    sigma: NumberLike = Field(None, description="Width in metres.")
    amplitude: NumberLike = None


class Stroke(_Request):
    points: Union[list[Point], None] = None
    radius: Scalar = Field(None, description="Metres kept clear on each side of the stroke.")


class FocusSpec(_Request):
    """Focused ellipse in grid metres."""
    x: NumberLike = None
    y: NumberLike = None
    rx: Scalar = None
    ry: Scalar = None
    rotation: Scalar = None

    @model_validator(mode="after")
    def _center_given(self):
        given = self.model_fields_set
        if (given or self.model_extra) and not {"x", "y"} <= given:
            raise ValueError("a focused area needs its center x and y")
        return self


class Scenario(_Request):
    stations: Union[list[Point], None] = None


# Deterministic map -----------------------------------------------------------

class MapLayer(_Request):
    """A shapefile layer drawn on the map, as /api/deterministic/layer returned it."""
    label: Union[StrictStr, None] = Field(None, description="Legend label.")
    color: Union[StrictStr, None] = Field(None, description="#rrggbb.")
    # Lines can hold many thousands of vertices; like grids, only the outer lists
    # are checked here and the service checks the numbers.
    lines: Union[list[list[Any]], None] = Field(None, description="Lines of [lon, lat] points.")
    points: Union[list[Any], None] = Field(None, description="[lon, lat] points.")


MapLayers = Annotated[Union[list[MapLayer], None], Field(description="Shapefile layers to draw.")]
# Display settings: they change what is drawn, never a number.
StationLabels = Annotated[Scalar, Field(description="Draw station names (default true).")]
MapStyle = Annotated[Scalar, Field(description="fill or contours (0.2 Ml contour lines).")]


class DetPreview(_Request):
    csv_text: Union[StrictStr, None] = Field(None, description="Station CSV text.")
    coord_mode: Scalar = Field(None, description="auto, latlon or utm.")
    utm_zone: Scalar = None
    utm_letter: Scalar = None


class DetRun(DetPreview):
    aoi_mode: Scalar = Field(None, description="square, latlon or shapefile.")
    clip: Scalar = None
    shapefile: Union[list[ShapefilePart], None] = None
    east_min: Scalar = None
    east_max: Scalar = None
    north_min: Scalar = None
    north_max: Scalar = None
    area_units: Scalar = Field(None, description="km, m or miles.")
    lon_min: Scalar = None
    lon_max: Scalar = None
    lat_min: Scalar = None
    lat_max: Scalar = None
    overlay_alpha: Scalar = None
    noise_mode: Scalar = Field(None, description="constant or column.")
    u_dot: Scalar = Field(None, description="Detection amplitude threshold (m/s).")
    noise_column: Scalar = None
    Vp: Scalar = None
    Vs: Scalar = None
    rho: Scalar = None
    Q: Scalar = None
    k_stress: Scalar = None
    delta_sigma: Scalar = Field(None, description="Stress drop (Pa).")
    view_mode: Scalar = Field(None, description="2d or 3d.")
    depth: Scalar = Field(None, description="Plan depth (m).")
    K: Scalar = Field(None, description="Stations that must detect.")
    z_min: Scalar = None
    z_max: Scalar = None
    dz: Scalar = None
    iso_mw: Scalar = None
    cross_sections: Scalar = None
    grid_spacing_m: Scalar = None
    vmin: Scalar = None
    vmax: Scalar = None
    shells: Shells = None
    f_min: Scalar = Field(None, description="Noise frequency min (Hz), shown on the saved figure only.")
    f_max: Scalar = Field(None, description="Noise frequency max (Hz), shown on the saved figure only.")
    events_csv: Union[StrictStr, None] = Field(None, description="Optional event catalog CSV text.")
    event_mag_type: Scalar = Field(None, description="auto, ml or mw: how to read the catalog magnitude.")
    map_style: MapStyle = None
    station_labels: StationLabels = None
    overlays: MapLayers = None


class DetView(_Request):
    run_id: Scalar = None
    depth: Scalar = None
    iso_mw: Scalar = None
    shells: Shells = None
    map_style: MapStyle = None
    station_labels: StationLabels = None
    overlays: MapLayers = None


class DetLayer(_Request):
    shapefile: Union[list[ShapefilePart], None] = None


class DetCatalog(_Request):
    min_magnitude: NumberLike = Field(..., description="Smallest magnitude to fetch.")
    start_date: Union[StrictStr, None] = Field(None, description="First day, YYYY-MM-DD (UTC).")
    end_date: Union[StrictStr, None] = Field(None, description="Last day, YYYY-MM-DD (UTC), included.")


class DetFigure(_Request):
    run_id: Scalar = None
    depth: Scalar = None


# Array design ----------------------------------------------------------------

class AdRun(_Request):
    mode: Scalar = Field(None, description="xy or map.")
    spacing: Scalar = None
    xmin: Scalar = None
    xmax: Scalar = None
    ymin: Scalar = None
    ymax: Scalar = None
    west: Scalar = None
    east: Scalar = None
    south: Scalar = None
    north: Scalar = None
    weights: Union[list[Weight], None] = None
    fixed: Union[list[Point], None] = None
    brushes: Union[list[Stroke], None] = None
    aoi: Union[list[list[Point]], None] = None
    n_new: Scalar = None
    min_distance: Scalar = None
    n_iter: Scalar = None
    min_azimuth: Scalar = None
    seed: Scalar = None


class AdShapefile(_Request):
    parts: Union[list[ShapefilePart], None] = None


class _AdGrid(_Request):
    """The design grid sent back with every follow-up calculation, plus the physics."""
    x: Union[list[Scalar], None] = None
    y: Union[list[Scalar], None] = None
    weight: Union[Grid, None] = Field(None, description="Weight per grid cell, rows of y.")
    area: Union[Grid, None] = Field(None, description="1 inside the area outline, rows of y.")
    focus: Union[FocusSpec, None] = None
    u: Scalar = None
    rho: Scalar = None
    vp: Scalar = None
    vs: Scalar = None
    q: Scalar = None
    k: Scalar = None
    stress: Scalar = None
    depth: Scalar = None
    k_sta: Scalar = None


class AdSensitivity(_AdGrid):
    designs: Union[list[Scenario], None] = None
    stats_only: Scalar = None


class AdVolume(_AdGrid):
    stations: Union[list[Point], None] = None
    n_fixed: Scalar = None
    iso_mw: Scalar = None
    mode: Scalar = None
    west: Scalar = Field(None, description="Map mode: bounds, so the 3D view can be drawn on the map.")
    east: Scalar = None
    south: Scalar = None
    north: Scalar = None
    shells: Shells = None


class AdOptimize(_AdGrid):
    stations: Union[list[Point], None] = None
    n_fixed: Scalar = None
    move: Union[list[NumberLike], None] = None
    iterations: Scalar = None
    min_distance: Scalar = None
    radius: Scalar = None
    mode: Scalar = None
    west: Scalar = None
    east: Scalar = None
    south: Scalar = None
    north: Scalar = None


def as_payload(model):
    """The request as the plain dict the services take: only the keys that were sent."""
    return model.model_dump(exclude_unset=True)


__all__ = [
    "AdOptimize", "AdRun", "AdSensitivity", "AdShapefile", "AdVolume",
    "DetCatalog", "DetFigure", "DetLayer", "DetPreview", "DetRun", "DetView", "MapLayer", "as_payload",
]
