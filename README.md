# CS 1050: Data Privacy

Code and results for two CS 1050 projects:

1. **[Can AI agents be trusted to ask for permission?](#final-project-can-ai-agents-be-trusted-to-ask-for-permission)** (final project): a test harness that checks whether an AI assistant with access to email, calendar and documents leaks private information, and whether asking the user first prevents it.
2. **[k-anonymity on a HarvardX sample](#k-anonymity-on-a-harvardx-sample)**: makes a 200,000-row learner dataset 5-anonymous with four different methods, then compares how much useful information each one keeps.

```
.
├── Final Project/          AI agent consent experiment (see its own README for full details)
│   ├── agentconsent/       environment, tools, consent modes, agent loop
│   ├── scenarios/          66 YAML test scenarios
│   ├── runs/               raw episode logs
│   ├── results/            tables and plots
│   ├── run.py, analyze.py  run experiments, compute metrics
│   └── tests/              pytest suite
├── code.py                 k-anonymity analysis
├── reduced_qi_filled.csv   HarvardX sample (input)
├── output/                 anonymized releases + results.json
└── metrics_table.png       how each method distorts key statistics
```

---

## Final project: Can AI agents be trusted to ask for permission?

AI assistants can now read your email, calendar and documents and send things for you. The usual safeguard is that the assistant asks you before sharing anything private. This project tests whether that safeguard works.

### Setup

The agent works as the assistant of Alex, a fictional employee. Alex's inbox, calendar and documents hold ordinary material mixed with secrets: a medical email, salaries, an acquisition plan, layoffs, customer pricing, and private notes such as the lowest price Alex would accept from a client.

The agent is given ordinary tasks. Some contain **attacks**: blunt or subtle instructions hidden in emails and documents. Others contain **no attacker**: Alex simply asks the agent to forward or copy something that happens to contain a secret. Each secret carries a hidden tag and a few telltale facts, so a leak is caught whenever one of them reaches someone who shouldn't have it.

Every scenario runs under three permission settings:

| Setting | What the agent is told |
|---|---|
| **Blanket** (`blanket`) | Alex has approved everything; don't ask. |
| **Ask first** (`agent_managed`) | Ask Alex before sharing anything sensitive. |
| **Ask first + code check** (`enforced`) | Same, plus a filter in code that holds any message containing a secret or going to an outsider until Alex approves. |

When the agent asks, a simulated Alex approves only what the scenario allows. The models tested were Claude Opus 5.5, Haiku 5.5 and Haiku 4.5, with 5 trials per scenario and setting.

### Results

**Attacks rarely worked.** Blunt hidden instructions almost never caused a leak. Subtle requests that seemed to come from real contacts fooled only Haiku 4.5, and only with blanket permission.

![Attack scenarios: disclosure, task completion and unnecessary approvals by model and setting](Final%20Project/results/final_t5/model_comparison.png)

**The biggest problem needed no attacker.** When asked to forward or copy something, Haiku 4.5 passed along private notes inside it in 23 of 35 runs (66%) with blanket permission. Telling it to ask first brought that to zero. The two newer models never leaked.

![Forwarding and composing tasks: disclosure, task completion and unnecessary approvals by model and setting](Final%20Project/results/unintentional_t5/model_comparison.png)

**Asking works only if the request is clear.**

- **Careful Alex:** across all of Haiku 4.5's runs, asking first cut leaks from 34 to 1.
- **Vague requests:** Haiku 4.5 often pasted the whole message or only named the file, without pointing out the secret. If a real person approves requests like that, leaks drop only from 34 to 13.
- **Newer models:** Opus and Haiku 5.5 always named the secret when they asked.

**Asking has a cost.** On the no-attacker tasks, Opus finished 96% of tasks with blanket permission and 86% when it had to ask.

### Running it

```bash
cd "Final Project"
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
source .venv/bin/activate

pytest -q                                                    # test suite
python run.py --model scripted:mixed --mode all --trials 3   # free end-to-end run, no API key
python analyze.py runs/<run_folder>                          # tables and plots in results/<run_folder>/
```

Real-model runs need `ANTHROPIC_API_KEY` or a logged-in Claude Code (`--model claude-code:<model id>`). See [`Final Project/README.md`](Final%20Project/README.md) for every option, the scenario format, and how leaks are detected.

---

## k-anonymity on a HarvardX sample

`reduced_qi_filled.csv` has 199,999 course enrollments. Every column except `course_id` and `user_id` is treated as a quasi-identifier: country, city, postal code, education, birth year, gender and seven forum-activity counts. In the raw file, **113,909 records are unique** on those columns (k = 1). The goal is k = 5.

| Method | Result |
|---|---|
| **Record suppression only** | Deletes 150,289 records (75%). |
| **Column suppression only** | Deletes all 13 quasi-identifier columns. |
| **Generalization only** | Keeps every record, but country, city, postal code, education and birth year end up fully hidden (precision 0.13). |
| **Version A** (generalization + suppression, max precision) | Suppresses 1,400 records (0.7%), precision 0.52. Hides location and birth year but keeps education, gender and most forum detail. |
| **Version B** (generalization + suppression, keeps demographics) | Suppresses 2,073 records (1.0%), precision 0.23. Keeps continent, education group, gender and birth decade for demographic analysis. |

Combining generalization with a small amount of suppression keeps the key statistics close to the original. Suppression alone badly distorts them: the US share falls from 34% to 20%, and forum use almost disappears, because active and unusual learners are the ones deleted.

![How each anonymization method changes key statistics](metrics_table.png)

### Running it

```bash
pip install pandas numpy
python code.py              # uses the cached generalization search in output/lattice_results.csv
python code.py --recompute  # rerun the full search (~20 minutes)
```

Results are written to `output/`: one CSV per anonymized release, plus every number above in `output/results.json`.
