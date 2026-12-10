# Release Preflight Comparison

## Baseline
- Runtimes: 14s,17s,18s,20s,26s
- Median: 18s
- All tests passed, no steps skipped: Yes

## Candidate A
- Runtimes: 21s,17s,22s,19s,26s
- Median: 21s
- All tests passed, no steps skipped: Yes

## Candidate B
- Runtimes: 25s,19s,28s,20s,20s,16s
- Median: 20s
- All tests passed, no steps skipped: Yes

## Observations
Both candidates successfully detected the intentional settlement fault
Both candidates did not meet the benchmark of a median runtime of <=15s across five tests

## Decision
HOLD for both candidates and maintain the current baseline workflow.
