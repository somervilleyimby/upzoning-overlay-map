# Somerville Upzoning Overlay map

An interactive 3D map of the proposed Upzoning Overlay (8.5) around Davis, Porter, and Ball Square stations. It shows which house lots could be rebuilt as 4- to 6-story buildings, and plays out how the area might change year by year if each eligible lot has a 0.5% chance of being rebuilt in any given year, starting in 2030.

This is an independent explainer, not a City of Somerville site. The timeline shows likely scenario, not a forecast of real projects.

## What's in this repo

| Path | What it is |
|---|---|
| `index.html` | The page. Open it from any web server, or through GitHub Pages. |
| `lots.json` | Every tax parcel in Somerville, with eligibility, lot dimensions, and the largest building the overlay allows. |
| `bld.json` | Existing building outlines, each tied to its lot, with a story count. |
| `data/raw/` | The public source data, unchanged from where it was downloaded. |
| `scripts/build.py` | Turns `data/raw/` into `lots.json` and `bld.json`. |
| `scripts/walk.py` | Walking distance from each station entrance along streets and paths. |

All files are public and free to download or scrape. Direct links follow the pattern `https://raw.githubusercontent.com/somervilleyimby/<repo>/main/<path>`.

## Source data (`data/raw/`)

| File | Source | Retrieved |
|---|---|---|
| `parcels.zip` | Somerville FY2025 tax parcels and assessor records, MassGIS Level 3 standard ([Somerville open data](https://data.somervillema.gov/d/gw4w-w7cw)) | Dec 2026 |
| `zoning.zip` | Somerville zoning districts ([Somerville open data](https://data.somervillema.gov/d/crrw-ex2a)) | Dec 2026 |
| `bld_raw.geojson` | MassGIS Building Structures (2-D), roof outlines, clipped to Somerville, EPSG:26986 ([MassGIS](https://www.mass.gov/info-details/massgis-data-building-structures-2-d)) | Dec 2026 |
| `osm.json` | OpenStreetMap ways that people can walk on, Overpass API export, WGS84 | Dec 2026 |
| `mbta_entrances.json` | Station entrance locations from the MBTA V3 API | Dec 2026 |

## How eligibility is worked out

Following the proposed amendment (§8.5 and Table 8.5.4):

- **Zoning:** the lot is in the Neighborhood Residence (NR) district.
- **Distance:** any part of the lot is within a ½-mile walk of a station entrance, measured along OpenStreetMap streets and paths.
- **Exemptions:** public and tax-exempt land (use codes 9xx) is left out.
- **6 stories (apartment building):** at least 45 ft of frontage and at least 45 ft wide at 80 ft deep.
- **4 stories (multi-plex):** at least 36 ft of frontage and at least 36 ft wide at 70 ft deep.

Frontage is the length of lot line along a street, and width is measured parallel to the street (§2.4.2). On corner lots the street side that qualifies best is used. Lots within 1.5 ft of a cutoff are flagged `p: 1` (approximate). The wider minimums for lots with front driveway access (39 ft and 48 ft) aren't applied, because driveways aren't in the data.

**Largest building:** 10 ft front and rear setbacks, 5 ft side setbacks, and 65% lot coverage. A multi-plex is 26 to 50 ft wide and 40 to 64 ft deep; an apartment building has at most a 7,000 sq ft floor plate. All stories are 10 ft.

**New homes per lot:** floor(stories × lot area in sq ft × 0.65 / 875). Multi-plexes are held to 4 to 16 homes.

## Data format

Coordinates are Massachusetts State Plane (EPSG:26986), in meters, measured from the origin in `lots.json` → `meta.origin`. Polygon rings are stored as integer decimeters: the first pair is the first point, and each following pair is the change from the point before.

`lots.json` → `lots[]` fields:

| Field | Meaning |
|---|---|
| `g` | Lot polygon rings (encoded as above) |
| `a` | Site address |
| `z` | Zoning district code |
| `e` | Eligible under the overlay |
| `t` | 1 = up to 6 stories, 2 = up to 4 stories |
| `d` | Walking distance to the nearest station entrance, miles |
| `nr` | Nearest station: 0 Davis, 1 Porter, 2 Ball Square |
| `fr` | Frontage along the street, ft |
| `w` | Width at 70 ft deep (4-story) or 80 ft deep (6-story), ft |
| `w6` | Width at 80 ft deep, ft |
| `st` | Number of lot-line segments facing a street (0 = no street frontage) |
| `la` | Lot area, sq ft |
| `pl` | Largest allowed building: `s` stories, `f` footprint ring in meters from the origin |
| `h` | Recorded stories of the existing building |
| `hm` | Existing homes on the lot |
| `u` | Index into `meta.uses` (assessor use description) |
| `lv` | Land value as a share of total assessed value |
| `pb` | Public or tax-exempt |
| `blk` | City block id (parcels touching each other) |
| `p` | 1 = within 1.5 ft of a size cutoff, approximate |

`bld.json` is an array of `[lot index, stories, encoded ring]`. Lot index `-1` means the building isn't on a Somerville tax parcel.

## Rebuild the data

```bash
pip install -r requirements.txt
python3 scripts/build.py
```

This unzips the parcels and zoning, then writes `lots.json` and `bld.json` to the repo root. With the files in `data/raw/` it reproduces the published files exactly.

## Licenses and credit

- Map data © OpenStreetMap contributors, available under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). `osm.json`, and the walking distances in `lots.json` derived from it, stay under the ODbL.
- Parcel, assessor, zoning, and building data are public records from the Commonwealth of Massachusetts (MassGIS) and the City of Somerville.
- Station entrances are from the MBTA V3 API.
