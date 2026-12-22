# Benchmark: does the agent find bugs?

The target is a small hotel booking API ([`hotel_api.py`](hotel_api.py)) with a hand-written contract ([`hotel_openapi.yaml`](hotel_openapi.yaml)) and 38 bugs that can be switched on one at a time. It is separate from the demo's sample API. Each bug is switched on alone, and it counts as found when a test fails that passed on the bug-free API.

{{TABLE}}

On the bug-free API, {{FALSE_ALARMS}} of {{TESTS}} tests fail, so there are {{FALSE_ALARMS}} false alarms. Those tests check {{TESTED}} of the contract's {{RULES}} rules.

## Before and after contract coverage

The API and all 38 bugs were written first and scored against the version of the agent that existed then.

| Version | Bugs found | False alarms | Tests |
| --- | --- | --- | --- |
| Example-based generation only | 11 of 38 | 8 | 30 |
| With contract coverage, real IDs and read-back checks | see above | see above | {{TESTS}} |

The first version mostly missed limits, formats and allowed values, because it tested a few of each. Its false alarms came from made-up IDs: it asked for a booking that never existed and reported the 422 as a bug.

## What it can't find

The three missed bugs give answers that are wrong but look right: a stay is charged for one night, and two search filters are ignored. Nothing in the contract says how a total is calculated or what a filter should return. Finding those needs a rule written by a person.

## How far to trust this

- One person wrote the API, the bugs and the agent, so this isn't an independent evaluation. The bug list was fixed before the agent was improved and hasn't been changed since.
- The bugs are single and clean. Real ones overlap.
- These scores use the offline generator, so they are repeatable. Tests written by an LLM come on top of the coverage step, not instead of it.

Run it yourself (about 5 seconds):

```bash
python benchmark/run.py
```

CI runs it on every push and fails if fewer than 35 bugs are found or if there is any false alarm.

## Every bug

| Bug | Kind | First test that caught it |
| --- | --- | --- |
{{ROWS}}
