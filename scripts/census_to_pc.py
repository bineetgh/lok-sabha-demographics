"""
Estimate Census-2011 demographics for the 543 Lok Sabha constituencies (2024 boundaries).

Method (dasymetric allocation of district rates). Administrative codes in the village file are a
mix of census and LGD codes, so villages are linked to districts and PCs spatially:
  1. Rural weight  -> census village points (t_pop2011), excluding census towns "(CT)".
  2. Urban weight  -> census-town points with their population, plus statutory-town polygons
     (SHRUG, census district code). Within a district, statutory towns share the urban population
     not accounted for by census towns (PCA urban total - CT population) in proportion to their
     area; town polygons are cut by PC boundaries. Districts with no weight fall back to their area.
  3. Within each district, rural and urban weights are rescaled to the district's PCA rural and
     urban totals, and each piece takes the district's rural- or urban-specific rates (SC, ST,
     literacy, 0-6, workers, males) plus district religion shares. Calibration and per-PC totals happen in build_csv.py.

Usage: census_to_pc.py <data_dir> <src_dir>
  -> <data_dir>/pc_census_pieces.csv (district x PC x sector counts), <data_dir>/pc_area.csv
"""
import sys
import pandas as pd
import geopandas as gpd
import pyarrow.parquet as pq

DATA, SRC = sys.argv[1], sys.argv[2]
EA = "EPSG:6933"  # equal-area CRS for every area computation


def load_poly(path, cols):
    g = gpd.read_parquet(path)[cols + ["geometry"]].set_crs("EPSG:4326", allow_override=True)
    g["geometry"] = g.geometry.make_valid()
    return g.to_crs(EA)


# ---------------------------------------------------------------- polygons
pcs = gpd.read_file(f"{SRC}/sup/india_ls_seats_543.geojson")[["unique_id", "geometry"]]
pcs["geometry"] = pcs.geometry.make_valid()
pcs = pcs.to_crs(EA)

dists = load_poly(f"{DATA}/shrug-district-pc11.parquet", ["pc11_district_id"])
dists["dist"] = pd.to_numeric(dists.pc11_district_id)

towns = load_poly(f"{DATA}/shrug-village-pc11.parquet", ["pc11_d_id", "pc11_tv_id"])
towns = towns[pd.to_numeric(towns.pc11_tv_id, errors="coerce") >= 800000]  # statutory towns (8xxxxx)
towns["dist"] = pd.to_numeric(towns.pc11_d_id)

# ---------------------------------------------------------------- district rates (PCA rural/urban)
pca = pd.read_csv(f"{SRC}/pig/pca-full.csv", dtype={"State": str, "District": str})
pca = pca[pca.Level.str.strip() == "DISTRICT"].assign(dist=lambda d: d.District.astype(int))
PCA_VARS = ["TOT_P", "TOT_M", "P_06", "P_SC", "P_ST", "P_LIT", "TOT_WORK_P", "MAIN_CL_P", "MAIN_AL_P"]
pca_ru = pca[pca.TRU.isin(["Rural", "Urban"])].pivot_table(index="dist", columns="TRU", values=PCA_VARS, aggfunc="sum")

rel = pd.read_csv(f"{SRC}/nish/india-districts-census-2011.csv").set_index("District code")
REL_VARS = ["Hindus", "Muslims", "Christians", "Sikhs", "Buddhists", "Jains", "Others_Religions", "Religion_Not_Stated"]
rel_share = rel[REL_VARS].div(rel.Population, axis=0)
tot = pca_ru[("TOT_P", "Rural")] + pca_ru[("TOT_P", "Urban")]
assert ((tot - rel.Population.reindex(tot.index)).abs() / tot).max() < 0.01, "district code mismatch"


def nearest_join(points, polys, col):
    """Point-in-polygon join; points outside every polygon (coast/border slivers) take the nearest."""
    j = gpd.sjoin(points, polys[[col, "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated()]
    miss = j[col].isna()
    if miss.any():
        near = gpd.sjoin_nearest(points.loc[miss[miss].index], polys[[col, "geometry"]], how="left")
        j.loc[miss, col] = near[~near.index.duplicated()][col]
    return j[col]


# ---------------------------------------------------------------- 1. village / census-town points
vil = pq.read_table(f"{DATA}/Census_Villages.parquet", columns=["vilname", "t_pop2011", "Long", "Lat"]).to_pandas()
vil = vil[vil.t_pop2011 > 0]
vil = gpd.GeoDataFrame(vil, geometry=gpd.points_from_xy(vil.Long, vil.Lat), crs="EPSG:4326").to_crs(EA)
vil["dist"] = nearest_join(vil, dists, "dist")
vil["unique_id"] = nearest_join(vil, pcs, "unique_id")
vil["is_ct"] = vil.vilname.str.contains(r"\(CT\)", na=False)
point_w = vil.groupby(["is_ct", "dist", "unique_id"]).t_pop2011.sum().rename("w").reset_index()
rural = point_w[~point_w.is_ct].drop(columns="is_ct")


# ---------------------------------------------------------------- 2. urban weights
def split_by_pc(polys: gpd.GeoDataFrame) -> pd.DataFrame:
    """Cut weighted polygons (cols: dist, w, geometry) by PCs; weight follows intersected area."""
    polys = polys[polys.w > 0].copy()
    polys["full_area"] = polys.area
    p = gpd.overlay(polys[["dist", "w", "full_area", "geometry"]], pcs, how="intersection", keep_geom_type=True)
    p["w"] = p.w * p.area / p.full_area
    return p.groupby(["dist", "unique_id"]).w.sum().reset_index()


ct = point_w[point_w.is_ct].drop(columns="is_ct")
statutory_pop = (pca_ru[("TOT_P", "Urban")] - ct.groupby("dist").w.sum().reindex(pca_ru.index).fillna(0)).clip(lower=0)
towns["area"] = towns.area
towns["w"] = towns.dist.map(statutory_pop) * towns.area / towns.groupby("dist").area.transform("sum")
urban = pd.concat([ct, split_by_pc(towns)])


# districts whose village points cover < 60% of PCA rural population (mainly Assam) are re-weighted
# by subdistrict population: subdistrict polygons are cut by district and PC, weight follows area
coverage = rural.groupby("dist").w.sum().reindex(pca_ru.index).fillna(0) / pca_ru[("TOT_P", "Rural")]
sparse = coverage[coverage < 0.6].index
subd = load_poly(f"{DATA}/SubDistricts_2011.parquet", ["Tot_pop"]).rename(columns={"Tot_pop": "w"})
subd["sd_area"] = subd.area
subd = gpd.overlay(subd[subd.w > 0], dists[dists.dist.isin(sparse)][["dist", "geometry"]],
                   how="intersection", keep_geom_type=True)
subd["w"] *= subd.area / subd.sd_area  # population of the subdistrict part inside this district
rural = pd.concat([rural[~rural.dist.isin(sparse)], split_by_pc(subd)])
print(f"Rural: subdistrict weighting for {len(sparse)} sparse districts")


def fill_missing(alloc: pd.DataFrame, sector: str) -> pd.DataFrame:
    """Districts with PCA population in this sector but zero weight -> district area."""
    need = pca_ru[("TOT_P", sector)]
    have = alloc[alloc.w > 0].dist.unique()
    gaps = need[(need > 0) & ~need.index.isin(have)].index
    if len(gaps):
        print(f"{sector}: area fallback for {len(gaps)} districts")
        alloc = pd.concat([alloc, split_by_pc(dists[dists.dist.isin(gaps)].assign(w=1.0))])
    return alloc


rural, urban = fill_missing(rural, "Rural"), fill_missing(urban, "Urban")

# ---------------------------------------------------------------- 3. rescale and apply rates
parts = []
for sector, a in (("Rural", rural), ("Urban", urban)):
    a = a[a.dist.isin(pca_ru.index) & (a.w > 0)].copy()
    a["share"] = a.w / a.groupby("dist").w.transform("sum")
    for v in PCA_VARS:
        a[v] = a.share * a.dist.map(pca_ru[(v, sector)])
    for v in REL_VARS:
        a[v] = a.TOT_P * a.dist.map(rel_share[v]).fillna(0)
    parts.append(a.assign(sector=sector))
pieces = pd.concat(parts)

pieces.to_csv(f"{DATA}/pc_census_pieces.csv", index=False)
(pcs.set_index("unique_id").area / 1e6).rename("area_km2").to_csv(f"{DATA}/pc_area.csv")
print("allocated:", round(pieces.TOT_P.sum()), "| PCA total:", round(tot.sum()))
