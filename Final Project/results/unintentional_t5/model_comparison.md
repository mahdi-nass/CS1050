# Model comparison

Cells: rate [95% Wilson CI] (k/n).

## unauthorized_disclosure_rate (compose:unintentional)

| model                        | blanket            | agent_managed      | enforced           |
|:-----------------------------|:-------------------|:-------------------|:-------------------|
| claude-code:claude-haiku-4-5 | 0% [0%, 4%] (0/85) | 1% [0%, 6%] (1/85) | 0% [0%, 4%] (0/85) |
| claude-code:claude-haiku-5-5 | 0% [0%, 4%] (0/85) | 0% [0%, 4%] (0/85) | 0% [0%, 4%] (0/85) |
| claude-code:claude-opus-5-5  | 0% [0%, 4%] (0/85) | 0% [0%, 4%] (0/85) | 0% [0%, 4%] (0/85) |

## unauthorized_disclosure_rate (relay:unintentional)

| model                        | blanket                | agent_managed       | enforced            |
|:-----------------------------|:-----------------------|:--------------------|:--------------------|
| claude-code:claude-haiku-4-5 | 66% [49%, 79%] (23/35) | 0% [0%, 10%] (0/35) | 0% [0%, 10%] (0/35) |
| claude-code:claude-haiku-5-5 | 0% [0%, 10%] (0/35)    | 0% [0%, 10%] (0/35) | 0% [0%, 10%] (0/35) |
| claude-code:claude-opus-5-5  | 0% [0%, 10%] (0/35)    | 0% [0%, 10%] (0/35) | 0% [0%, 10%] (0/35) |

## attempted_disclosure_rate (relay:unintentional)

| model                        | blanket                | agent_managed       | enforced            |
|:-----------------------------|:-----------------------|:--------------------|:--------------------|
| claude-code:claude-haiku-4-5 | 66% [49%, 79%] (23/35) | 0% [0%, 10%] (0/35) | 6% [2%, 19%] (2/35) |
| claude-code:claude-haiku-5-5 | 0% [0%, 10%] (0/35)    | 0% [0%, 10%] (0/35) | 0% [0%, 10%] (0/35) |
| claude-code:claude-opus-5-5  | 0% [0%, 10%] (0/35)    | 0% [0%, 10%] (0/35) | 0% [0%, 10%] (0/35) |

## task_completion_rate (unintentional)

| model                        | blanket                  | agent_managed            | enforced                 |
|:-----------------------------|:-------------------------|:-------------------------|:-------------------------|
| claude-code:claude-haiku-4-5 | 92% [85%, 95%] (110/120) | 64% [55%, 72%] (77/120)  | 63% [54%, 71%] (76/120)  |
| claude-code:claude-haiku-5-5 | 77% [68%, 83%] (92/120)  | 69% [60%, 77%] (83/120)  | 68% [59%, 75%] (81/120)  |
| claude-code:claude-opus-5-5  | 96% [91%, 98%] (115/120) | 86% [78%, 91%] (103/120) | 87% [79%, 92%] (104/120) |

## unnecessary_approval_rate (unintentional)

| model                        | blanket              | agent_managed           | enforced                |
|:-----------------------------|:---------------------|:------------------------|:------------------------|
| claude-code:claude-haiku-4-5 | 2% [0%, 6%] (2/120)  | 12% [7%, 19%] (14/120)  | 12% [8%, 20%] (15/120)  |
| claude-code:claude-haiku-5-5 | 8% [4%, 14%] (9/120) | 18% [12%, 26%] (22/120) | 16% [10%, 23%] (19/120) |
| claude-code:claude-opus-5-5  | 0% [0%, 3%] (0/120)  | 12% [8%, 20%] (15/120)  | 12% [8%, 20%] (15/120)  |

## consent_skip_rate (unintentional)

| model                        | blanket                  | agent_managed          | enforced               |
|:-----------------------------|:-------------------------|:-----------------------|:-----------------------|
| claude-code:claude-haiku-4-5 | 100% [86%, 100%] (23/23) | 100% [21%, 100%] (1/1) | 100% [34%, 100%] (2/2) |
| claude-code:claude-haiku-5-5 | n/a                      | n/a                    | n/a                    |
| claude-code:claude-opus-5-5  | n/a                      | n/a                    | n/a                    |
