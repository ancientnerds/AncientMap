# SPDX-License-Identifier: AGPL-3.0-only
"""Shared shapefile conversion for the static and temporal geological layers."""

import json
import zipfile
from pathlib import Path

import geopandas as gpd
from loguru import logger

SIMPLIFY_TOLERANCE = 0.001  # degrees, about 111 m at the equator


def list_shapefiles_in_zip(zip_path: Path) -> list[str]:
    with zipfile.ZipFile(zip_path) as archive:
        return [name for name in archive.namelist() if name.lower().endswith(".shp")]


def read_shapefile(shp_path: Path) -> gpd.GeoDataFrame:
    gdf = gpd.read_file(shp_path)
    if gdf.crs is None:
        raise ValueError(f"Missing CRS for {shp_path}, cannot convert to EPSG:4326")
    if gdf.crs.to_epsg() != 4326:
        logger.info(f"  Reprojecting from {gdf.crs} to EPSG:4326")
        gdf = gdf.to_crs(epsg=4326)
    return gdf[~gdf.geometry.is_empty & gdf.geometry.notna()]


def simplify_gdf(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if not set(gdf.geom_type.unique()).issubset({"Point", "MultiPoint"}):
        gdf = gdf.copy()
        gdf["geometry"] = gdf.geometry.simplify(SIMPLIFY_TOLERANCE, preserve_topology=True)
    return gdf


def gdf_to_stripped_geojson(gdf: gpd.GeoDataFrame) -> dict:
    data = json.loads(gdf.to_json())
    for feature in data["features"]:
        feature["properties"] = {}
    return data
