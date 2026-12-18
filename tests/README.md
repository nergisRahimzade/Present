# Tests

## Test projects

Pick the actual links before the event.

| # | Project | What it tests | Link |
|---|---|---|---|
| 1 | Our own repo | Full run; also the live demo | |
| 2 | Repo with numbers in its README | Number check | |
| 3 | Repo whose README names tools missing from its dependency files | README vs code check | |
| 4 | Project with a JS-heavy demo site | Failed scrape is skipped with a warning | |
| 5 | Repo with a short README | `not_enough_info` | |

## Verifier test set

10 hand-written claims with known verdicts: 3 supported, 3 contradicted (2 numeric),
2 with no source, 2 tech claims checked against dependency files.
Run after each verifier layer; target is 8 of 10 correct.
