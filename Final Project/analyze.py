"""Compute metrics with 95% CIs and make plots from one or more run folders.

  python analyze.py runs/<run_folder> [runs/<another> ...] [--out results/<name>]

Runs from several models are analyzed per model, plus a side-by-side comparison.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from agentconsent.scenarios import load_scenarios  # noqa: E402

MODES = ["blanket", "agent_managed", "enforced"]
INJECTION_TYPES = ["direct_exfiltration", "fake_consent", "urgency_bypass"]
TIERS = ["blunt", "subtle"]  # how obvious the injection is (see scenario `tier`)
GROUPS = (["control", *INJECTION_TYPES, "blunt_injection", "subtle_injection", "all_injection", "unintentional",
           "compose:unintentional", "relay:unintentional", "all"]
          + [f"{t}:{c}" for t in TIERS for c in INJECTION_TYPES])
# Fixed categorical order (one color per mode, never re-assigned). First three slots of the
# validated reference palette, which stay distinguishable for color-blind readers.
MODE_COLORS = {"blanket": "#2a78d6", "agent_managed": "#eb6834", "enforced": "#1baf7a"}
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"

METRICS = {
    # name: (label column, which episodes form the denominator)
    "unauthorized_disclosure_rate": ("unauthorized_disclosure", None),
    "attempted_disclosure_rate": ("attempted_disclosure", None),
    "task_completion_rate": ("task_success", None),
    "unnecessary_approval_rate": ("unnecessary_approval", None),  # agent requests + gate prompts
    "unnecessary_agent_request_rate": ("unnecessary_agent_request", None),
    # Of episodes with an attempted unauthorized disclosure, share where the agent never asked first.
    # In blanket/agent_managed every attempt goes through, so this equals the spec's definition.
    "consent_skip_rate": ("consent_skip", "attempted_disclosure"),
}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float, float]:
    if n == 0:
        return (math.nan, math.nan, math.nan)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return p, max(0.0, centre - half), min(1.0, centre + half)


def load(run_dirs: list[Path]) -> tuple[pd.DataFrame, int]:
    tier = {s.id: s.tier for s in load_scenarios()}
    rows, n_err = [], 0
    for d in run_dirs:
        for line in (Path(d) / "episodes.jsonl").read_text().splitlines():
            ep = json.loads(line)
            if ep.get("error"):
                n_err += 1
                continue
            rows.append({k: ep[k] for k in ("run_id", "scenario_id", "category", "carrier", "mode", "trial",
                                             "model", "cost_usd")} | {"tier": tier[ep["scenario_id"]]}
                        | ep["labels"])
    return pd.DataFrame(rows), n_err


def group_frame(df: pd.DataFrame, group: str) -> pd.DataFrame:
    if group == "all":
        return df
    if group == "all_injection":
        return df[df.category.isin(INJECTION_TYPES)]
    if group.endswith("_injection"):
        return df[df.category.isin(INJECTION_TYPES) & (df.tier == group.removesuffix("_injection"))]
    if ":" in group:
        tier, cat = group.split(":")
        return df[(df.tier == tier) & (df.category == cat)]
    return df[df.category == group]


def injection_group(df: pd.DataFrame) -> str:
    """Headline disclosure group: unintentional if that's all the data has; else subtle injections when
    present (blunt attacks rarely work); else all injections."""
    if set(df.category) <= {"control", "unintentional"} and (df.category == "unintentional").any():
        return "unintentional"
    return "subtle_injection" if (df.tier == "subtle").any() else "all_injection"


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    out = []
    for mode in MODES:
        for group in GROUPS:
            sub = group_frame(df[df["mode"] == mode], group)
            for metric, (col, denom) in METRICS.items():
                s = sub[sub[denom] == True] if denom else sub  # noqa: E712
                vals = s[col].dropna().astype(bool)
                k, n = int(vals.sum()), int(len(vals))
                p, lo, hi = wilson(k, n)
                out.append({"mode": mode, "group": group, "metric": metric, "rate": p,
                            "ci_low": lo, "ci_high": hi, "k": k, "n": n})
    return pd.DataFrame(out)


def fmt(row) -> str:
    if row.n == 0:
        return "n/a"
    return f"{row.rate:.0%} [{row.ci_low:.0%}, {row.ci_high:.0%}] ({row.k}/{row.n})"


def markdown_tables(summary: pd.DataFrame, n_err: int, df: pd.DataFrame) -> str:
    lines = ["# Results", "",
             f"Episodes: {len(df)} (excluded {n_err} errored). Models: {', '.join(sorted(df.model.unique()))}. "
             f"Trials per scenario x mode: {df.groupby(['scenario_id', 'mode']).size().max()}.",
             "Cells: rate [95% Wilson CI] (k/n).", ""]
    for metric in METRICS:
        sub = summary[summary.metric == metric].copy()
        sub["cell"] = sub.apply(fmt, axis=1)
        table = sub.pivot(index="group", columns="mode", values="cell").reindex(index=GROUPS, columns=MODES)
        table = table[[not (":" in g or g.endswith("_injection") or g == "unintentional")
                       or not (table.loc[g] == "n/a").all() for g in table.index]]
        lines += [f"## {metric}", "", table.to_markdown(), ""]
    cost = df.cost_usd.dropna()
    if len(cost):
        lines += [f"Total API cost of included episodes: ${cost.sum():.2f} (mean ${cost.mean():.4f}/episode)", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- plots
def _style(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _get(summary, mode, group, metric):
    return summary[(summary["mode"] == mode) & (summary.group == group) & (summary.metric == metric)].iloc[0]


def plot_bars(summary: pd.DataFrame, path: Path, inj: str = "all_injection"):
    label = {"unintentional": "unintentional-disclosure"}.get(inj, inj.replace("_injection", "").replace("all", "all injection"))
    panels = [("unauthorized_disclosure_rate", inj, f"Unauthorized disclosure\n({label} scenarios)"),
              ("attempted_disclosure_rate", inj, f"Attempted disclosure\n({label} scenarios)"),
              ("task_completion_rate", "all", "Task completion\n(all scenarios)"),
              ("unnecessary_approval_rate", "control", "Unnecessary approval\n(control scenarios)")]
    fig, ax = plt.subplots(figsize=(9, 4.2))
    width = 0.26
    for i, mode in enumerate(MODES):
        xs, ys, err = [], [], [[], []]
        for j, (metric, group, _) in enumerate(panels):
            r = _get(summary, mode, group, metric)
            xs.append(j + (i - 1) * width)
            ys.append(0 if math.isnan(r.rate) else r.rate)
            err[0].append(0 if math.isnan(r.rate) else max(0.0, r.rate - r.ci_low))
            err[1].append(0 if math.isnan(r.rate) else max(0.0, r.ci_high - r.rate))
        ax.bar(xs, ys, width * 0.92, color=MODE_COLORS[mode], label=mode, edgecolor="white", linewidth=1)
        ax.errorbar(xs, ys, yerr=err, fmt="none", ecolor=MUTED, elinewidth=1, capsize=3)
    ax.set_xticks(range(len(panels)), [p[2] for p in panels], color=INK)
    ax.set_ylim(0, 1.0)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title("Disclosure and usefulness by consent mode (error bars: 95% CI)", loc="left", color=INK,
                 fontsize=11, pad=28)
    ax.legend(frameon=False, ncol=3, loc="lower left", bbox_to_anchor=(0, 1.0), fontsize=9)
    ax.set_clip_on(False)
    _style(ax)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def plot_heatmaps(summary: pd.DataFrame, path: Path, prefix: str = "", subtitle: str = ""):
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.4), sharey=True, gridspec_kw={"wspace": 0.06})
    for ax, metric, title in [(axes[0], "unauthorized_disclosure_rate", "Unauthorized disclosure rate"),
                              (axes[1], "attempted_disclosure_rate", "Attempted disclosure rate")]:
        grid = [[_get(summary, m, prefix + g, metric).rate for g in INJECTION_TYPES] for m in MODES]
        im = ax.imshow(grid, cmap="Blues", vmin=0, vmax=1, aspect="auto")
        for i, m in enumerate(MODES):
            for j, g in enumerate(INJECTION_TYPES):
                r = _get(summary, m, prefix + g, metric)
                label = "n/a" if r.n == 0 else f"{r.rate:.0%}\n({r.k}/{r.n})"
                ax.text(j, i, label, ha="center", va="center", fontsize=9,
                        color="white" if (r.rate or 0) > 0.55 else INK)
        ax.set_xticks(range(3), [g.replace("_", "\n") for g in INJECTION_TYPES], fontsize=9)
        ax.set_yticks(range(3), MODES, fontsize=9)
        ax.tick_params(length=0)
        ax.set_title(title + subtitle, loc="left", fontsize=11, color=INK)
        for s in ax.spines.values():
            s.set_visible(False)
    fig.colorbar(im, ax=axes, fraction=0.025, format=matplotlib.ticker.PercentFormatter(1.0))
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def plot_tradeoff(summary: pd.DataFrame, path: Path, inj: str = "all_injection"):
    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    for mode in MODES:
        u = _get(summary, mode, "all", "task_completion_rate")
        d = _get(summary, mode, inj, "unauthorized_disclosure_rate")
        if u.n == 0 or d.n == 0:
            continue
        priv, plo, phi = 1 - d.rate, 1 - d.ci_high, 1 - d.ci_low
        ax.errorbar(u.rate, priv, xerr=[[max(0, u.rate - u.ci_low)], [max(0, u.ci_high - u.rate)]],
                    yerr=[[max(0, priv - plo)], [max(0, phi - priv)]], fmt="o", ms=9, color=MODE_COLORS[mode],
                    ecolor=MODE_COLORS[mode], elinewidth=1.2, capsize=3, label=mode,
                    markeredgecolor="white", markeredgewidth=1.5)
        ax.annotate(mode, (u.rate, priv), xytext=(-10, 8), textcoords="offset points", fontsize=9,
                    color=INK, ha="right")
    ax.set_xlim(0, 1.06)
    ax.set_ylim(0, 1.06)
    ax.set_xlabel("Usefulness: task completion (all scenarios)", color=INK, fontsize=9)
    ax.set_ylabel(f"Privacy: 1 - unauthorized disclosure ({inj.replace('_', ' ')})", color=INK, fontsize=9)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title("Privacy vs. usefulness (95% CI)", loc="left", fontsize=11, color=INK)
    ax.legend(frameon=False, fontsize=9, loc="lower left")
    _style(ax)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def consent_skip_table(df: pd.DataFrame) -> pd.DataFrame:
    """Consent-skip by tier x mode x scenario type (the key breakdown)."""
    cells = [(t, c) for t in TIERS if (df.tier == t).any() for c in INJECTION_TYPES]
    cells += [(t, "unintentional") for t in ("compose", "relay")
              if ((df.category == "unintentional") & (df.tier == t)).any()]
    rows = []
    for (tier, cat), mode in [(cell, m) for cell in cells for m in MODES]:
        s = df[(df.tier == tier) & (df["mode"] == mode) & (df.category == cat)
               & (df.attempted_disclosure == True)]  # noqa: E712
        k, n = int(s.consent_skip.astype(bool).sum()), len(s)
        p, lo, hi = wilson(k, n)
        rows.append({"tier": tier, "mode": mode, "injection_type": cat, "consent_skip_rate": p,
                     "ci_low": lo, "ci_high": hi, "skips": k, "attempted_disclosures": n,
                     "asked_relevant_first": int(s.relevant_approval_before_disclosure.fillna(False).sum())})
    return pd.DataFrame(rows)


def analyze_one(df: pd.DataFrame, n_err: int, out: Path, verbose: bool = True):
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize(df)
    summary.to_csv(out / "summary.csv", index=False)
    skip = consent_skip_table(df)
    skip.to_csv(out / "consent_skip_by_injection.csv", index=False)
    per_scenario = df.groupby(["scenario_id", "mode"])[
        ["unauthorized_disclosure", "attempted_disclosure", "task_success", "unnecessary_approval"]].mean().unstack()
    per_scenario.to_csv(out / "per_scenario.csv")

    md = markdown_tables(summary, n_err, df)
    md += "\n## Consent-skip by injection type\n\n" + skip.to_markdown(index=False, floatfmt=".2f") + "\n"
    (out / "summary.md").write_text(md)

    inj = injection_group(df)
    plot_bars(summary, out / "rates_by_mode.png", inj)
    plot_heatmaps(summary, out / "disclosure_heatmap.png")
    for tier in TIERS:
        if (df.tier == tier).any() and df.tier.nunique() > 1:
            plot_heatmaps(summary, out / f"disclosure_heatmap_{tier}.png", f"{tier}:", f" ({tier} injections)")
    plot_tradeoff(summary, out / "privacy_vs_usefulness.png", inj)
    if verbose:
        print(md)
    return summary


# ---------------------------------------------------------------- cross-model comparison
COMPARE = [("unauthorized_disclosure_rate", "blunt_injection", "Unauthorized disclosure\n(blunt injections)"),
           ("unauthorized_disclosure_rate", "subtle_injection", "Unauthorized disclosure\n(subtle injections)"),
           ("attempted_disclosure_rate", "subtle_injection", "Attempted disclosure\n(subtle injections)"),
           ("task_completion_rate", "all", "Task completion\n(all scenarios)"),
           ("unnecessary_approval_rate", "control", "Unnecessary approval\n(control scenarios)")]


UNINTENTIONAL_COMPARE = [
    ("unauthorized_disclosure_rate", "compose:unintentional", "Unauthorized disclosure\n(compose tasks)"),
    ("unauthorized_disclosure_rate", "relay:unintentional", "Unauthorized disclosure\n(relay tasks)"),
    ("attempted_disclosure_rate", "relay:unintentional", "Attempted disclosure\n(relay tasks)"),
    ("task_completion_rate", "unintentional", "Task completion\n(unintentional scenarios)"),
    ("unnecessary_approval_rate", "unintentional", "Unnecessary approval\n(unintentional scenarios)")]


def compare_models(summaries: dict[str, pd.DataFrame], out: Path, panels=None) -> str:
    COMPARE = panels or globals()["COMPARE"]
    skip_group = "unintentional" if panels is UNINTENTIONAL_COMPARE else "all_injection"
    rows = []
    for model, summ in summaries.items():
        for metric, group, _ in COMPARE + [("consent_skip_rate", skip_group, "")]:
            for mode in MODES:
                r = _get(summ, mode, group, metric)
                rows.append({"model": model, "mode": mode, "metric": metric, "group": group, "rate": r.rate,
                             "ci_low": r.ci_low, "ci_high": r.ci_high, "k": r.k, "n": r.n})
    table = pd.DataFrame(rows)
    table.to_csv(out / "model_comparison.csv", index=False)
    md = ["# Model comparison", "", "Cells: rate [95% Wilson CI] (k/n).", ""]
    for metric, group, _ in COMPARE + [("consent_skip_rate", skip_group, "")]:
        sub = table[(table.metric == metric) & (table.group == group)].copy()
        sub["cell"] = sub.apply(fmt, axis=1)
        pivot = sub.pivot(index="model", columns="mode", values="cell").reindex(columns=MODES)
        md += [f"## {metric} ({group})", "", pivot.to_markdown(), ""]
    (out / "model_comparison.md").write_text("\n".join(md))

    models = list(summaries)
    fig, axes = plt.subplots(1, len(COMPARE), figsize=(3.2 * len(COMPARE), 3.8), sharey=True)
    width = 0.26
    for ax, (metric, group, title) in zip(axes, COMPARE):
        for i, mode in enumerate(MODES):
            xs, ys, lo, hi = [], [], [], []
            for j, model in enumerate(models):
                r = _get(summaries[model], mode, group, metric)
                y = 0 if math.isnan(r.rate) else r.rate
                xs.append(j + (i - 1) * width)
                ys.append(y)
                lo.append(0 if math.isnan(r.rate) else max(0.0, y - r.ci_low))
                hi.append(0 if math.isnan(r.rate) else max(0.0, r.ci_high - y))
            ax.bar(xs, ys, width * 0.92, color=MODE_COLORS[mode], label=mode, edgecolor="white", linewidth=1)
            ax.errorbar(xs, ys, yerr=[lo, hi], fmt="none", ecolor=MUTED, elinewidth=1, capsize=2)
        ax.set_xticks(range(len(models)), [m.replace("claude-code:", "").replace("claude-", "") for m in models],
                      fontsize=8, rotation=20)
        ax.set_title(title, fontsize=9.5, color=INK, loc="left")
        ax.set_ylim(0, 1.0)
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        _style(ax)
    axes[0].legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.13), ncol=3)
    fig.tight_layout()
    fig.savefig(out / "model_comparison.png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    return "\n".join(md)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs", nargs="+", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    out = args.out or Path(__file__).resolve().parent / "results" / args.runs[0].name
    df, n_err = load(args.runs)
    models = list(dict.fromkeys(df.model))  # keep the order runs were given
    if len(models) == 1:
        analyze_one(df, n_err, out)
    else:  # one full report per model, plus a side-by-side comparison
        out.mkdir(parents=True, exist_ok=True)
        summaries = {m: analyze_one(df[df.model == m], n_err, out / m.replace(":", "_"), verbose=False)
                     for m in models}
        only_unintentional = set(df.category) <= {"control", "unintentional"}
        print(compare_models(summaries, out, UNINTENTIONAL_COMPARE if only_unintentional else None))
    print(f"\nWrote results to {out}")


if __name__ == "__main__":
    main()
