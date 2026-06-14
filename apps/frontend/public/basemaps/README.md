# Basemaps (offline-capable)

Drop a **PMTiles** basemap file here (e.g. `egypt.pmtiles`) and point the platform at it:

```
UPM_BASEMAP_STYLE_URL=/basemaps/egypt.pmtiles
```

Files in `public/` are served at the site root (vite in dev, nginx in prod). MapLibre reads the
single `.pmtiles` file via HTTP range requests through the built-in `pmtiles://` protocol —
**no tile server needed**, works fully offline once the file is here.

## How to get a `.pmtiles` for Egypt

**Important:** a `.gpkg` (GeoPackage) cannot be used directly by a web map. It must be tiled first.

**Easiest — download a ready extract (recommended):**
- Use the Protomaps extract tool (https://app.protomaps.com/) — draw a box around Egypt, download
  the `.pmtiles`. It matches the Protomaps style this app builds automatically. Put it here.

**From your own `egypt.gpkg`** (needs [tippecanoe](https://github.com/felt/tippecanoe), Linux/WSL/Docker):
```bash
# 1) gpkg -> GeoJSONSeq (needs GDAL/ogr2ogr)
ogr2ogr -f GeoJSONSeq egypt.geojsonl egypt.gpkg
# 2) tile it -> mbtiles, then convert to pmtiles
tippecanoe -o egypt.mbtiles -zg --drop-densest-as-needed egypt.geojsonl
pmtiles convert egypt.mbtiles egypt.pmtiles
```
(The auto-style assumes the Protomaps schema. A custom-schema PMTiles needs its own `style.json`,
which you can also set as `UPM_BASEMAP_STYLE_URL`.)

## Just want streets right now (with internet)
Skip files entirely — point at a hosted MapLibre style:
```
UPM_BASEMAP_STYLE_URL=https://demotiles.maplibre.org/style.json
```

When `UPM_BASEMAP_STYLE_URL` is empty, the map renders on a dark canvas (points still show).
