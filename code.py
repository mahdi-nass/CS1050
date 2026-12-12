"""
k-anonymity analysis of the HarvardX sample (reduced_qi_filled.csv).

Every column except course_id and user_id is a quasi-identifier, and a blank
value counts as a value of its own. Writes anonymized files and results.json to
output/. The generalization search takes ~20 minutes and is cached in
output/lattice_results.csv; pass --recompute to rerun it.
"""

import itertools
import json
import os
import sys

import numpy as np
import pandas as pd

K = 5
OUT = "output"
IDS = ["course_id", "user_id"]
FORUM = ["nforum_posts", "nforum_votes", "nforum_endorsed", "nforum_threads",
         "nforum_comments", "nforum_pinned", "nforum_events"]
QI = ["cc_by_ip", "city", "postalCode", "LoE", "YoB", "gender"] + FORUM


def class_sizes(df, cols):
    """Size of the equivalence class each row belongs to."""
    return df.groupby(cols, dropna=False)[cols[0]].transform("size")


def k_of(df, cols):
    return int(class_sizes(df, cols).min())


def suppress_records(df):
    keep = class_sizes(df, QI) >= K
    return df[keep], int((~keep).sum())


def fewer_than_k_people(df):
    """Rows count toward k, but one learner can appear in several courses."""
    g = df.groupby(QI, dropna=False)
    small = g["user_id"].nunique() < K
    return int(small.sum()), int(g.size()[small].sum())


def metrics(df):
    forum = df[FORUM].astype(int)
    yob = pd.to_numeric(df["YoB"], errors="coerce")
    country = df["cc_by_ip"][df["cc_by_ip"] != ""]
    return {
        "us_share_of_known_country": float((country == "US").mean()),
        "india_share_of_known_country": float((country == "IN").mean()),
        "used_forum": float((forum.sum(axis=1) > 0).mean()),
        "mean_forum_posts": float(forum["nforum_posts"].mean()),
        "born_before_1960_of_known": float((yob < 1960).sum() / yob.notna().sum()),
    }


# ---- generalization hierarchies: level 0 is the raw value, the last is "*" ----

CONTINENT = {code: name for name, codes in {
    "Africa": "AO BF BI BJ BW CD CF CG CI CM CV DJ DZ EG ER ET GA GH GM GN GQ GW KE KM LR LS "
              "LY MA MG ML MR MU MW MZ NA NE NG RE RW SC SD SL SN SO SS SZ TD TG TN TZ UG YT ZA ZM ZW",
    "Asia": "AE AF AM AZ BD BH BN BT CN GE HK ID IL IN IQ IR JO JP KG KH KR KW KZ LA LB LK MM MN "
            "MO MV MY NP OM PH PK PS QA SA SG SY TH TJ TL TM TR TW UZ VN YE",
    "Europe": "AD AL AT AX BA BE BG BY CH CY CZ DE DK EE ES FI FO FR GB GG GI GR HR HU IE IM IS "
              "IT JE LI LT LU LV MC MD ME MK MT NL NO PL PT RO RS RU SE SI SK UA",
    "N. America": "AG AI AW BB BM BQ BS BZ CA CR CU CW DM DO GD GL GP GT HN HT JM KN KY LC MF MQ "
                  "MX NI PA PR SV TC TT US VC VI",
    "S. America": "AR BO BR CL CO EC GF GY PE PY SR UY VE",
    "Oceania": "AS AU FJ FM GU MH MP NC NR NZ PF PG SB TO VU WS",
}.items() for code in codes.split()}

LOE_GROUP = {"none": "secondary or less", "el": "secondary or less", "jhs": "secondary or less",
             "hs": "secondary or less", "a": "undergraduate", "b": "undergraduate",
             "m": "graduate", "p": "graduate", "p_se": "graduate", "p_oth": "graduate",
             "other": "other", "null": "", "": ""}
GENDER_GROUP = {"m": "m", "f": "f", "o": "other/unknown", "null": "other/unknown", "": "other/unknown"}


def bins(edges, labels):
    def f(s):
        x = pd.to_numeric(s, errors="coerce")
        out = pd.cut(x, bins=edges, labels=labels, right=False).astype(object)
        return out.where(x.notna(), "").astype(str)
    return f


def year_bins(step, lo=1940, hi=2010):
    inner = list(range(lo, hi, step))
    edges = [-np.inf] + inner + [np.inf]
    labels = [f"<{inner[0]}"] + [f"{a}-{b - 1}" for a, b in zip(inner, inner[1:])] + [f">={inner[-1]}"]
    return bins(edges, labels)


raw = lambda s: s
star = lambda s: pd.Series("*", index=s.index)
inf = np.inf

HIERARCHY = {
    "cc_by_ip": [raw, lambda s: s.map(CONTINENT).fillna(""), star],
    "city": [raw, star],
    "postalCode": [raw, lambda s: s.str[:3], lambda s: s.str[:1], star],
    "LoE": [raw, lambda s: s.map(LOE_GROUP), star],
    "YoB": [raw, year_bins(5), year_bins(10), bins([-inf, 1960, 1980, 2000, inf],
                                                   ["<1960", "1960-1979", "1980-1999", ">=2000"]), star],
    "gender": [raw, lambda s: s.map(GENDER_GROUP), star],
    **{c: [raw,
           bins([0, 1, 2, 5, 10, 20, 50, inf], ["0", "1", "2-4", "5-9", "10-19", "20-49", "50+"]),
           bins([0, 1, 10, inf], ["0", "1-9", "10+"]),
           bins([0, 1, inf], ["0", "1+"]),
           star] for c in FORUM},
}
TOP = {c: len(HIERARCHY[c]) - 1 for c in QI}

# The forum columns share a level within each group to keep the search small.
GROUPS = {"activity": ["nforum_posts", "nforum_votes", "nforum_threads", "nforum_comments"],
          "rare": ["nforum_endorsed", "nforum_pinned"],
          "events": ["nforum_events"]}
DIMS = ["cc_by_ip", "city", "postalCode", "LoE", "YoB", "gender"] + list(GROUPS)


def to_node(levels):
    return {c: lvl for d, lvl in zip(DIMS, levels) for c in GROUPS.get(d, [d])}


class Lattice:
    def __init__(self, df):
        self.df = df
        self.values = {(c, l): fn(df[c]).astype(str) for c in QI for l, fn in enumerate(HIERARCHY[c])}
        self.codes = {key: pd.factorize(v)[0].astype(np.int64) for key, v in self.values.items()}

    def class_sizes(self, node):
        key = np.zeros(len(self.df), dtype=np.int64)
        for c in QI:
            codes = self.codes[(c, node[c])]
            key = key * (codes.max() + 1) + codes
            if key.max() > 2**40:  # re-number before the combined key overflows
                key = pd.factorize(key)[0]
        _, inv, counts = np.unique(key, return_inverse=True, return_counts=True)
        return counts[inv]

    def evaluate(self, node):
        sz = self.class_sizes(node)
        kept = sz[sz >= K]
        return {"k": int(sz.min()), "suppressed": int((sz < K).sum()),
                "classes": int(round((1.0 / kept).sum())),
                "prec": 1 - np.mean([node[c] / TOP[c] for c in QI])}

    def apply(self, node):
        out = self.df[IDS].copy()
        for c in QI:
            out[c] = self.values[(c, node[c])].values
        return out


def max_keepable_columns(df):
    """Largest sets of columns that are K-anonymous together. Any such set can only
    contain columns that are K-anonymous on their own."""
    candidates = [c for c in QI if k_of(df, [c]) >= K]
    for r in range(len(candidates), 0, -1):
        found = [list(s) for s in itertools.combinations(candidates, r) if k_of(df, list(s)) >= K]
        if found:
            return found
    return []


def main():
    os.makedirs(OUT, exist_ok=True)
    df = pd.read_csv("reduced_qi_filled.csv", dtype=str, keep_default_na=False)
    N = len(df)
    R = {"N": N}

    # 1. Baseline
    sizes = df.groupby(QI, dropna=False).size()
    R["baseline"] = {"k": int(sizes.min()), "classes": len(sizes),
                     "unique_records": int((sizes == 1).sum())}
    print(f"[1] k = {R['baseline']['k']}, {R['baseline']['unique_records']} unique rows")

    # 2. Record suppression only
    rs, deleted = suppress_records(df)
    rs.to_csv(f"{OUT}/record_suppressed.csv", index=False)
    groups, rows = fewer_than_k_people(rs)
    R["record_suppression"] = {"deleted": deleted, "remaining": len(rs), "pct_deleted": deleted / N,
                               "classes_with_lt_k_distinct_users": groups,
                               "records_in_those_classes": rows}
    print(f"[2] record suppression deletes {deleted} rows ({deleted / N:.1%})")

    # 3. Column suppression only (also with "null" treated as blank)
    keep = max_keepable_columns(df)
    keep_null_blank = max_keepable_columns(df.replace({"LoE": {"null": ""}, "gender": {"null": ""}}))
    R["column_suppression"] = {"columns_deleted": len(QI) - (len(keep[0]) if keep else 0),
                               "keepable_sets": keep,
                               "keepable_sets_null_as_blank": keep_null_blank}
    print(f"[3] column suppression deletes {R['column_suppression']['columns_deleted']} columns")

    # 4/5. Search every combination of generalization levels, skipping levels
    # that on their own already force more than 5% of rows to be deleted.
    lat = Lattice(df)

    def too_costly(d, lvl):
        return any((np.bincount(codes)[codes] < K).sum() > 0.05 * N
                   for codes in (lat.codes[(c, lvl)] for c in GROUPS.get(d, [d])))

    allowed = [[lvl for lvl in range(TOP[GROUPS.get(d, [d])[0]] + 1) if not too_costly(d, lvl)]
               for d in DIMS]

    cache = f"{OUT}/lattice_results.csv"
    if os.path.exists(cache) and "--recompute" not in sys.argv:
        res = pd.read_csv(cache)
    else:
        res = pd.DataFrame([{**dict(zip(DIMS, lv)), **lat.evaluate(to_node(lv))}
                            for lv in itertools.product(*allowed)])
        res.to_csv(cache, index=False)
    print(f"[4] {len(res)} generalizations evaluated")

    def summary(row):
        node = to_node([int(row[d]) for d in DIMS])
        return node, {"levels": {d: int(row[d]) for d in DIMS},
                      "columns_fully_hidden": [c for c in QI if node[c] == TOP[c]],
                      "suppressed_records": int(row["suppressed"]),
                      "precision": round(float(row["prec"]), 4),
                      "equivalence_classes": int(row["classes"])}

    def release(row, path):
        node, info = summary(row)
        final, deleted = suppress_records(lat.apply(node))
        assert k_of(final, QI) >= K and deleted == info["suppressed_records"]
        final.to_csv(path, index=False)
        groups, rows = fewer_than_k_people(final)
        return {**info, "records": len(final),
                "classes_with_lt_k_distinct_users": groups, "records_in_those_classes": rows}

    # 4. Generalization only: no rows deleted; prefer hiding the fewest columns.
    pure = res[res.suppressed == 0].copy()
    pure["hidden"] = [len(summary(r)[1]["columns_fully_hidden"]) for _, r in pure.iterrows()]
    pure = pure.sort_values(["hidden", "prec", "classes"], ascending=[True, False, False])
    R["generalization_only"] = {"satisfying": len(pure),
                                "best": [release(pure.iloc[0], f"{OUT}/generalized_only.csv")]}
    print(f"[4] generalization only hides at least {pure.hidden.min()} columns")

    # 5. Combined. A: most detail kept with at most 1% of rows deleted.
    #    B: keeps demographics (continent, birth decade, education group, gender)
    #       and yes/no forum flags.
    best_1pct = res[res.suppressed <= 0.01 * N].sort_values(["prec", "classes"], ascending=False).iloc[0]
    b_levels = {"cc_by_ip": 1, "city": 1, "postalCode": 3, "LoE": 1, "YoB": 2,
                "gender": 1, "activity": 3, "rare": 4, "events": 4}
    b_row = res.set_index(DIMS).loc[tuple(b_levels.values())]
    R["combination"] = {
        "release_A_max_precision_1pct": release(best_1pct, f"{OUT}/combined_A_max_precision.csv"),
        "release_B_demographic": release({**b_levels, **b_row}, f"{OUT}/combined_B_demographic.csv"),
    }
    for name, r in R["combination"].items():
        print(f"[5] {name}: deletes {r['suppressed_records']} rows")

    # How each release changes headline numbers, using the original values of
    # the rows it keeps.
    def kept(path):
        ids = pd.MultiIndex.from_frame(pd.read_csv(path, dtype=str, keep_default_na=False)[IDS])
        return df[pd.MultiIndex.from_frame(df[IDS]).isin(ids)]

    R["distortion"] = {"original": metrics(df),
                       "record_suppression": metrics(rs),
                       "release_A": metrics(kept(f"{OUT}/combined_A_max_precision.csv")),
                       "release_B": metrics(kept(f"{OUT}/combined_B_demographic.csv"))}

    with open(f"{OUT}/results.json", "w") as f:
        json.dump(R, f, indent=2)


if __name__ == "__main__":
    main()
