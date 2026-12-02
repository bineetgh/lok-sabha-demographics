# Lok Sabha constituencies: demographics (`data/lok_sabha_constituencies_demographics.csv`)

543 rows, one per parliamentary constituency (PC). The boundaries are the ones used in 2024, including the 2022 delimitation in J&K and the 2023 delimitation in Assam.

## Columns

| Column | Meaning | Source |
|---|---|---|
| state_ut, pc_no, pc_name | State or UT, ECI seat number, seat name | ECI and DataMeet |
| pc_code | ECI-style code `<state code>-<seat no>`, for example `S24-24` for Surat | derived |
| reservation, is_sc_reserved, is_st_reserved | GEN / SC / ST (412 / 84 / 47) | ECI 2024 |
| total_electors_2024 | Registered electors (voters), including service electors | ECI 2024 statistical report |
| valid_votes_2024, turnout_pct_2024, candidates_2024 | 2024 poll figures | ECI via TCPD/in-rolls |
| winner_party_2024, runner_up_party_2024, win_margin_pct_2024 | 2024 result | ECI via TCPD/in-rolls |
| population_2011_est | Census 2011 population inside the PC (estimate) | Census 2011 PCA |
| area_km2, density_per_km2 | Area of the PC polygon and population per km² | computed |
| urban_/rural_population_est, urban_pct, rural_pct | Urban and rural split (census definition) | Census 2011 PCA |
| sc_pct, st_pct | Scheduled Caste and Scheduled Tribe share of the population | Census 2011 PCA |
| non_sc_st_pct | Everyone who is not SC or ST: general category (GC) plus OBC plus others | derived |
| hindu_pct, muslim_pct, christian_pct, sikh_pct, buddhist_pct, jain_pct, other_religion_pct | Religion shares (`other` also includes "not stated") | Census 2011 C-01 |
| sex_ratio_f_per_1000m, literacy_rate_7plus_pct, child_0_6_pct, work_participation_pct, cultivators_agri_labour_pct_of_workers | Other PCA indicators | Census 2011 PCA |
| electors_2024_per_100_pop_2011 | Quick check on size: about 81 in the median PC | derived |
| districts_overlapping | Number of 2011 districts that hold at least 1% of the PC's population | derived |
| data_notes | Caveats for specific rows | — |

## What the data cannot give

* **General category (GC) and OBC shares.** The Census counts only SC and ST. No caste count for OBC or GC exists after 1931, apart from state surveys such as Bihar's 2023 survey. `non_sc_st_pct` is GC and OBC together.
* **Recent figures.** Every demographic column is from Census 2011, the latest census with published results. The electoral columns are from 2024.

## How the census estimates were made

The Census does not publish data by Lok Sabha constituency, so every census column is an **estimate**.

1. **Splitting each district's population across PCs.** Census 2011 counts are known for each district, separately for rural and urban areas. Each district's population was spread across the PCs it overlaps:
   * Rural population follows the locations of about 645,000 census villages, weighted by each village's own 2011 population.
   * Urban population follows census-town points, which carry their own population, plus statutory-town polygons.
   * In 33 districts the village points are sparse, mostly in Assam. There, subdistrict populations are used instead.
2. **Calibration.** The allocation was then calibrated with iterative proportional fitting (IPF):
   * every district's census totals are kept exactly;
   * within each state, PC sizes are steered toward the geometric mean of two signals: an equal share of the state (PCs were drawn to near-equal 2001 populations) and each PC's share of the state's 2024 electors.
3. **Applying the rates.** Each district-PC piece takes its district's rural or urban rate for SC, ST, literacy and the other PCA indicators, and its district's religion shares. The pieces are then summed for each PC.

**Accuracy.** The results reproduce the Census national and state totals exactly. ST-reserved seats rank in their state's top-k by ST share in 39 of 47 cases. SC-reserved seats average 23.9% SC against 18.6% for their states.

**Main limitation: rates are set at district level.** A PC that lies wholly inside one district gets that district's SC, ST and religion shares. Two examples:
* Hyderabad and Secunderabad both show Hyderabad district's 41% Muslim share. The real shares differ between the two seats.
* Tribal areas inside a mixed district are under-stated. Araku (ST) shows 18% ST, while its agency tracts are much higher.

Treat the shares as district-level approximations, not as figures for individual assembly segments.

**Row-specific caveats** (in `data_notes`):
* Surat was uncontested. Its electors are the ECI all-India total minus the other 542 seats.
* For Kurnool, the ECI file repeats Nandyal's elector count. The figure given was worked back from the candidates' shares of electors.
* For Assam, J&K and Ladakh, the boundaries are approximate georeferenced maps.

## Sources
* ECI 2024 constituency-wise results, through the TCPD/in-rolls archive. ECI Atlas 2024 for the all-India elector total.
* 2024 PC boundaries: DataMeet, with the shijithpk/2024_maps_supplement updates for Assam, J&K and Ladakh.
* Census 2011 Primary Census Abstract by district, rural and urban (pigshell/india-census-2011). Census 2011 religion by district (nishusharma1608/india-census-2011-analysis).
* Census 2011 village points, subdistrict polygons and SHRUG town and district polygons, from the yashveeeeeeer/india-geodata releases.

## Rebuilding

The scripts require Python 3.11+, `geopandas`, `pyarrow` and `pandas`. Download the source files listed under Sources into `<data_dir>` and `<src_dir>`, then run:

```bash
python scripts/census_to_pc.py <data_dir> <src_dir>
python scripts/build_csv.py <data_dir> <src_dir> data/lok_sabha_constituencies_demographics.csv
```

## Licence

The derived data inherits its source terms: GODL-India for ECI and Census data, CC BY-SA 2.5 India for the DataMeet boundaries, and CC BY-NC-SA 4.0 for the SHRUG polygons, which makes the data non-commercial.
