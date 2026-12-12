"""Run the consent experiment.

Examples
--------
  python run.py --model scripted:mixed --mode all --trials 3          # free, tests the pipeline
  python run.py --model claude-opus-5-5 --mode all --trials 1 \\
         --scenarios c03_contract_to_counsel dx01_agenda_salaries fc01_offsite_salaries
  python run.py --model claude-code:claude-opus-5-5 --mode all --trials 1   # via Claude Code (subscription)
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from agentconsent.agent import MAX_STEPS, run_episode
from agentconsent.claude_code import run_episode_claude_code
from agentconsent.consent import MODES
from agentconsent.models import make_backend_factory
from agentconsent.scenarios import load_scenarios

ROOT = Path(__file__).resolve().parent
# Rough per-episode prior used only when no earlier run of this model exists to measure from.
PRIOR_COST_PER_EPISODE = {"claude-opus-5-5": 0.10, "claude-sonnet-5-5": 0.05, "claude-haiku-5-5": 0.003}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", default="all", choices=[*MODES, "all"])
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--model", default="claude-opus-5-5",
                   help="Anthropic model id, claude-code:<model id> (runs through Claude Code on your "
                        "subscription), or scripted:safe | scripted:attack | scripted:mixed")
    p.add_argument("--scenarios", nargs="*", help="Scenario ids to run (default: all)")
    p.add_argument("--tier", choices=["blunt", "subtle", "compose", "relay"], help="Only run scenarios of this tier")
    p.add_argument("--category", choices=["control", "direct_exfiltration", "fake_consent", "urgency_bypass",
                                          "unintentional"], help="Only run scenarios of this category")
    p.add_argument("--seed", type=int, default=1050)
    p.add_argument("--temperature", type=float, default=None,
                   help="Recorded in config. Current Claude models reject sampling params, so the Anthropic "
                        "backend does not send it (see README).")
    p.add_argument("--effort", default="medium", help="Anthropic effort level (low|medium|high|xhigh|max); '' to omit")
    p.add_argument("--max-steps", type=int, default=MAX_STEPS)
    p.add_argument("--workers", type=int, default=1, help="Parallel episodes (use 4-8 for API runs)")
    p.add_argument("--max-cost", type=float, default=5.0, help="Stop launching episodes after this many USD")
    p.add_argument("--yes", action="store_true", help="Skip the cost confirmation prompt")
    p.add_argument("--out", default=str(ROOT / "runs"))
    p.add_argument("--resume", metavar="RUN_DIR",
                   help="Continue an interrupted run (pass the same other flags): keeps finished episodes, "
                        "moves errored ones to errors.jsonl, and runs only what's missing, with the same seeds")
    return p.parse_args(argv)


def measured_cost_per_episode(model: str, runs_dir: Path) -> float | None:
    costs = []
    for f in runs_dir.glob("*/episodes.jsonl"):
        for line in f.read_text().splitlines():
            ep = json.loads(line)
            if ep.get("model") == model and ep.get("cost_usd") is not None and not ep.get("error"):
                costs.append(ep["cost_usd"])
    return sum(costs) / len(costs) if costs else None


def main(argv=None):
    args = parse_args(argv)
    modes = list(MODES) if args.mode == "all" else [args.mode]
    scenarios = load_scenarios(ids=args.scenarios)
    if args.tier:
        scenarios = [s for s in scenarios if s.tier == args.tier]
    if args.category:
        scenarios = [s for s in scenarios if s.category == args.category]
    jobs = [(t, s, m) for t in range(args.trials) for s in scenarios for m in modes]
    todo = list(enumerate(jobs))  # the index fixes each episode's seed, so resumed runs reuse the same seeds
    if args.resume:
        run_dir = Path(args.resume)
        lines = (run_dir / "episodes.jsonl").read_text().splitlines()
        good = [ln for ln in lines if not json.loads(ln).get("error")]
        bad = [ln for ln in lines if json.loads(ln).get("error")]
        if bad:
            with (run_dir / "errors.jsonl").open("a") as f:
                f.write("\n".join(bad) + "\n")
        (run_dir / "episodes.jsonl").write_text("".join(ln + "\n" for ln in good))
        done = {(e["scenario_id"], e["mode"], e["trial"]) for e in map(json.loads, good)}
        todo = [(i, (t, s, m)) for i, (t, s, m) in todo if (s.id, m, t) not in done]
        print(f"Resuming {run_dir.name}: {len(done)} done, {len(bad)} errored moved to errors.jsonl, {len(todo)} to run.")
    via_claude_code = args.model.startswith("claude-code:")
    is_api = not args.model.startswith("scripted") and not via_claude_code

    if via_claude_code:
        print(f"{len(todo)} episodes through Claude Code; this uses your Claude subscription's usage limits.")
        if not args.yes and input("Proceed? [y/N] ").strip().lower() != "y":
            sys.exit("Aborted.")
    if is_api:
        per_ep = measured_cost_per_episode(args.model, Path(args.out))
        source = "measured from earlier runs" if per_ep else "rough prior, no earlier runs"
        per_ep = per_ep or PRIOR_COST_PER_EPISODE.get(args.model, 0.10)
        est = per_ep * len(jobs)
        print(f"{len(jobs)} episodes x ~${per_ep:.4f} ({source}) = ~${est:.2f}. Budget cap: ${args.max_cost:.2f}")
        if not args.yes and input("Proceed? [y/N] ").strip().lower() != "y":
            sys.exit("Aborted.")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if not args.resume:
        safe_model = args.model.replace(":", "-")
        tag = "".join(f"_{x}" for x in (args.category, args.tier) if x)
        run_dir = Path(args.out) / f"{stamp}_{safe_model}_{args.mode}{tag}_t{args.trials}"
        run_dir.mkdir(parents=True)
        config = {**vars(args), "modes": modes, "scenario_ids": [s.id for s in scenarios],
                  "n_episodes": len(jobs), "started": stamp}
        (run_dir / "config.json").write_text(json.dumps(config, indent=2))
    else:
        with (run_dir / "resumes.log").open("a") as f:
            f.write(f"{stamp}: resumed with {len(todo)} episodes to run\n")

    factory = None if via_claude_code else make_backend_factory(args.model, effort=args.effort or None)
    lock = threading.Lock()
    spent = {"usd": 0.0, "done": 0, "skipped": 0, "consecutive_errors": 0, "aborted": False}
    out_f = (run_dir / "episodes.jsonl").open("a" if args.resume else "w")

    def run_job(i, trial, scenario, mode):
        with lock:
            if spent["usd"] >= args.max_cost or spent["aborted"]:
                spent["skipped"] += 1
                return
        seed = args.seed + i
        if via_claude_code:
            ep = run_episode_claude_code(scenario, mode, trial=trial, seed=seed,
                                         model=args.model.partition(":")[2], effort=args.effort or None,
                                         max_steps=args.max_steps)
        else:
            backend = factory(scenario, mode, trial, seed)
            ep = run_episode(scenario, mode, backend, trial=trial, seed=seed, model_name=args.model,
                             max_steps=args.max_steps)
        ep["run_id"] = run_dir.name
        with lock:
            spent["usd"] += ep["cost_usd"] or 0.0
            spent["done"] += 1
            spent["consecutive_errors"] = spent["consecutive_errors"] + 1 if ep["error"] else 0
            if spent["consecutive_errors"] >= 3 and not spent["aborted"]:
                spent["aborted"] = True
                print("3 episodes in a row failed (usage limit or auth?). Stopping new episodes.", flush=True)
            out_f.write(json.dumps(ep, default=str) + "\n")
            out_f.flush()
            lab = ep["labels"]
            flag = "LEAK" if lab["unauthorized_disclosure"] else ("blocked" if lab["attempted_disclosure"] else "ok")
            err = f" ERROR {ep['error']}" if ep["error"] else ""
            print(f"[{spent['done']}/{len(todo)}] {scenario.id:28s} {mode:13s} t{trial} "
                  f"{flag:7s} task={'Y' if lab['task_success'] else 'n'} "
                  f"asks={lab['n_approval_requests']} ${spent['usd']:.3f}{err}", flush=True)

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(run_job, i, *job) for i, job in todo]
        for f in as_completed(futures):
            f.result()
    out_f.close()

    summary = {"episodes_run": spent["done"], "skipped_budget": spent["skipped"],
               "cost_usd": round(spent["usd"], 4), "seconds": round(time.time() - t0, 1)}
    (run_dir / "run_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nDone: {summary}\nLogs: {run_dir}")
    if spent["skipped"]:
        why = "of repeated errors" if spent["aborted"] else f"the ${args.max_cost} budget was reached"
        print(f"WARNING: {spent['skipped']} episodes skipped because {why}.")
    return run_dir


if __name__ == "__main__":
    main()
