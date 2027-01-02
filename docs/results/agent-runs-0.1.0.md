# Real runs of the agents, skill 0.1.0

2027-01-02. **These are development results, not the benchmark**: the cases are the ones Rootproof was
built with, and nothing was held out. Made with `scripts/agent_runs.py`, Claude Code 2.1.358 and
`claude-opus-5-6`. One line for each run is in
[`agent-runs-0.1.0.jsonl`](agent-runs-0.1.0.jsonl).

Seven cases, each three times with four agents and three times with one: 42 runs, one at a time.
Every run was a new session in an empty folder with only Rootproof's tools. The complaints are vague
and say nothing of the cause.

"Right" means that the planted cause was verified and no other cause was named. With no bug, it means
that the case ended as insufficient evidence.

| Case | Right, four | Right, one | Seconds, four | Seconds, one | Tool calls, four | Tool calls, one |
| --- | --- | --- | --- | --- | --- | --- |
| `B001` | 3 of 3 | 3 of 3 | 403 | 314 | 39 | 25 |
| `B002` | 3 of 3 | 3 of 3 | 216 | 109 | 40 | 20 |
| `B003` | 3 of 3 | 3 of 3 | 244 | 117 | 45 | 21 |
| `B004` | 3 of 3 | 3 of 3 | 234 | 109 | 43 | 22 |
| `B005` | 3 of 3 | 3 of 3 | 238 | 106 | 45 | 25 |
| `S001` | 3 of 3 | 3 of 3 | 451 | 300 | 48 | 28 |
| No bug | 3 of 3 | 3 of 3 | 239 | 141 | 46 | 19 |
| **All** | **21 of 21** | **21 of 21** | **289** | **171** | **44** | **23** |

Times and calls are averages. Tokens, as Claude Code reports them: 437,000 a run with four agents and
280,000 with one, most of them read from its cache; 15,900 and 5,700 of them written by the model.

## What this says

- **Four agents were not more accurate than one.** Both were right every time. Four took 1.7 times as
  long, 1.9 times the tool calls and 1.6 times the tokens.
- **The skeptic changed no conclusion.** In the 18 runs with four agents that named a cause, its
  challenge led to a reworded statement in 5. The suspect never changed, and every cause was verified at
  the first attempt. It was never needed here, which is not the same as being useless: given a planted
  wrong cause by hand, it rejected it, for the right reason.

## What it does not say

- **That the agents would do this well on a real bug.** `repo_locate` shows a planted bug's buggy and
  correct paths side by side, as `if …:` with only the condition hidden. In all 36 runs with a bug the
  agents saw such a branch, and in 31 the claim or its challenge remarks on it. A real bug has no correct
  version next to it. The generated copy of the code, due before the week 4 benchmark, removes this.
- **Which mode is better.** With every run right there is nothing to compare. That takes harder cases.
- Three runs of a case are few, and one model on one host is one setup.

## Seen on the way

- With a complaint that says almost nothing, the evidence agent spent 31 to 41 calls cutting one day
  into smaller and smaller windows. The result was right, but the budget of 60 calls was close: 49 were
  used. Left as it is, since a change to the skill means a new version and all runs again.
- Calls with a wrong argument were refused 2 to 3 times a run, and the agents corrected themselves.
- Six more sessions are not counted, because they never reached their case: five started before
  Rootproof's server had connected, which the script now waits for, and one lost the internet. Each was
  run again.
