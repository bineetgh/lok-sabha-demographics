"""
Merge 2024 Lok Sabha results (ECI via TCPD/in-rolls) with Census-2011 PC estimates into one CSV.
Usage: build_csv.py <data_dir> <src_dir> <out_csv>
"""
import re
import numpy as np
import sys
import pandas as pd
import geopandas as gpd

DATA, SRC, OUT = sys.argv[1:4]
ALL_INDIA_ELECTORS_2024 = 979_751_847  # ECI Atlas 2024, Annexure III (incl. Surat)


def norm(s: str) -> str:
    """Lower-case alphanumerics only; 'and' == '&' so state spellings line up."""
    return re.sub(r"[^a-z0-9]", "", str(s).lower().replace("&", "and"))


# ---------------------------------------------------------------- PC master list (543)
pcs = gpd.read_file(f"{SRC}/sup/india_ls_seats_543.geojson").drop(columns="geometry")
pcs["pc_no"] = pcs.ls_seat_code.astype(int)
pcs["skey"] = pcs.state_ut_name.map(norm)

# ---------------------------------------------------------------- 2024 results (winner rows)
res = pd.read_csv(f"{DATA}/inrolls_ge24.csv.gz", low_memory=False)
win = res[res.Position == 1].copy()
win["skey"] = win.State_Name.str.replace("_", " ").map(norm)
win = win.rename(columns={"Constituency_No": "pc_no"})
runner = res[res.Position == 2][["State_Name", "Constituency_No", "Party"]] \
    .rename(columns={"Constituency_No": "pc_no", "Party": "runner_up_party_2024"})
win = win.merge(runner, on=["State_Name", "pc_no"], how="left")

# the only state spelling that differs between the two sources
win["skey"] = win.skey.replace({"andamanandnicobarislands": "andamanandnicobar"})
assert set(win.skey) <= set(pcs.skey), set(win.skey) - set(pcs.skey)

df = pcs.merge(win, on=["skey", "pc_no"], how="left", validate="1:1")

# Assam 2023 delimitation: source lacks reservation type -> ECI notified categories
assam = {"KOKRAJHAR": "ST", "DIPHU": "ST", "SILCHAR": "SC"}
m = df.state_ut_name.eq("Assam")
df.loc[m, "Constituency_Type"] = df.loc[m, "Constituency_Name"].map(assam).fillna("GEN")
# J&K (2022 delimitation) and Ladakh seats are all unreserved; source leaves the type blank
jk = df.state_ut_name.isin(["Jammu & Kashmir", "Ladakh"])
df.loc[jk, "Constituency_Type"] = df.loc[jk, "Constituency_Type"].fillna("GEN")

notes = pd.Series("", index=df.index)
geo_approx = df.state_ut_name.isin(["Assam", "Jammu & Kashmir", "Ladakh"])
notes[geo_approx] = "post-2022/23 delimitation boundary is approximate (georeferenced); census estimates less precise"

# Kurnool: ECI file repeats Nandyal's elector count -> back-calculated from candidate vote shares
kurnool = df.Constituency_Name.eq("KURNOOLU")
df.loc[kurnool, "Electors"] = 1_721_500
notes[kurnool] = "electors approx.: ECI source duplicates Nandyal's figure; derived from candidates' % of electors"

# Surat (uncontested): not in results file -> electors derived from ECI all-India total
surat = df.ls_seat_name.str.upper().eq("SURAT")
df.loc[surat, ["Constituency_Name", "Constituency_Type", "Party", "N_Cand"]] = ["SURAT", "GEN", "BJP", 1]
df.loc[surat, "Electors"] = ALL_INDIA_ELECTORS_2024 - df.loc[~surat, "Electors"].sum()
notes[surat] = "uncontested 2024; electors = ECI all-India total minus other 542 PCs"
assert df.Electors.notna().all() and len(df) == 543, "unmatched PCs remain"

# ---------------------------------------------------------------- census estimates + calibration
# The dasymetric prior (district x PC x sector pieces) is calibrated by IPF so that:
#   rows    -> every district's PCA rural/urban population is preserved exactly;
#   columns -> PC sizes within a state follow sqrt(equal share x 2024-elector share). PCs were
#              drawn to near-equal 2001 populations; 2024 electors capture later growth, so the
#              geometric mean is used as the 2011 size signal.
pieces = pd.read_csv(f"{DATA}/pc_census_pieces.csv")
COUNT_VARS = [c for c in pieces.columns if c not in ("dist", "unique_id", "w", "share", "sector")]

st = df.set_index("unique_id").state_ut_code
pieces["state"] = pieces.unique_id.map(st)
elec = df.set_index("unique_id").Electors
size = np.sqrt(elec / elec.groupby(st).transform("sum") * (1 / st.groupby(st).transform("size")))
state_pop = pieces.groupby("state").TOT_P.sum()
col_target = state_pop.reindex(st).values * (size / size.groupby(st).transform("sum"))

x = pieces.TOT_P.to_numpy(dtype=float).copy()
row_key = pieces.dist.astype(str) + "|" + pieces.sector
row_target = pieces.groupby(row_key).TOT_P.transform("sum").to_numpy()
for _ in range(200):
    col_sum = pd.Series(x).groupby(pieces.unique_id.values).transform("sum").to_numpy()
    x *= np.divide(pieces.unique_id.map(col_target).to_numpy(), col_sum, out=np.ones_like(x), where=col_sum > 0)
    row_sum = pd.Series(x).groupby(row_key.values).transform("sum").to_numpy()
    x *= np.divide(row_target, row_sum, out=np.ones_like(x), where=row_sum > 0)
factor = np.divide(x, pieces.TOT_P.to_numpy(), out=np.zeros_like(x), where=pieces.TOT_P.to_numpy() > 0)
pieces[COUNT_VARS] = pieces[COUNT_VARS].mul(factor, axis=0)

c = pieces.groupby("unique_id")[COUNT_VARS].sum()
by_sector = pieces.pivot_table(index="unique_id", columns="sector", values="TOT_P", aggfunc="sum").fillna(0)
c["urban_pop"], c["rural_pop"] = by_sector["Urban"], by_sector["Rural"]
major = pieces.groupby(["unique_id", "dist"]).TOT_P.sum().reset_index()
major = major[major.TOT_P > 0.01 * major.groupby("unique_id").TOT_P.transform("sum")]
c["n_districts"] = major.groupby("unique_id").dist.nunique()
c = c.join(pd.read_csv(f"{DATA}/pc_area.csv", index_col="unique_id"))
df = df.join(c, on="unique_id")
pop = df.TOT_P


def pct(x):
    return (100 * x / pop).round(2)


out = pd.DataFrame({
    "state_ut": df.state_ut_name,
    "pc_no": df.pc_no,
    "pc_code": df.state_ut_code + "-" + df.pc_no.astype(str).str.zfill(2),   # ECI style, e.g. S24-24
    "pc_name": df.ls_seat_name,
    "reservation": df.Constituency_Type,  # GEN / SC / ST
    "is_sc_reserved": df.Constituency_Type.eq("SC"),
    "is_st_reserved": df.Constituency_Type.eq("ST"),
    # ---- electoral (2024)
    "total_electors_2024": df.Electors.round().astype("Int64"),
    "valid_votes_2024": df.Valid_Votes.round().astype("Int64"),
    "turnout_pct_2024": df.Turnout_Percentage,
    "candidates_2024": df.N_Cand.astype("Int64"),
    "winner_party_2024": df.Party,
    "runner_up_party_2024": df.runner_up_party_2024,
    "win_margin_pct_2024": df.Margin_Percentage,
    # ---- population (Census 2011, estimated on 2024 boundaries)
    "population_2011_est": pop.round().astype("Int64"),
    "area_km2": df.area_km2.round(0).astype("Int64"),
    "density_per_km2": (pop / df.area_km2).round(0).astype("Int64"),
    "urban_population_est": df.urban_pop.round().astype("Int64"),
    "rural_population_est": df.rural_pop.round().astype("Int64"),
    "urban_pct": pct(df.urban_pop),
    "rural_pct": pct(df.rural_pop),
    # ---- social groups
    "sc_pct": pct(df.P_SC),
    "st_pct": pct(df.P_ST),
    "non_sc_st_pct": pct(pop - df.P_SC - df.P_ST),
    # ---- religion
    "hindu_pct": pct(df.Hindus),
    "muslim_pct": pct(df.Muslims),
    "christian_pct": pct(df.Christians),
    "sikh_pct": pct(df.Sikhs),
    "buddhist_pct": pct(df.Buddhists),
    "jain_pct": pct(df.Jains),
    "other_religion_pct": pct(df.Others_Religions + df.Religion_Not_Stated),
    # ---- other indicators
    "sex_ratio_f_per_1000m": (1000 * (pop - df.TOT_M) / df.TOT_M).round(0).astype("Int64"),
    "literacy_rate_7plus_pct": (100 * df.P_LIT / (pop - df.P_06)).round(2),
    "child_0_6_pct": pct(df.P_06),
    "work_participation_pct": pct(df.TOT_WORK_P),
    "cultivators_agri_labour_pct_of_workers": (100 * (df.MAIN_CL_P + df.MAIN_AL_P) / df.TOT_WORK_P).round(2),
    "electors_2024_per_100_pop_2011": (100 * df.Electors / pop).round(1),
    "districts_overlapping": df.n_districts.astype("Int64"),
    "data_notes": notes,
})
# keep ECI order: state, then PC number
out = out.sort_values(["state_ut", "pc_no"]).reset_index(drop=True)
out.to_csv(OUT, index=False)
print(out.shape, out.reservation.value_counts().to_dict())
