# Behaviour files

[`Writer.feature`](Writer.feature), [`Reviewer.feature`](Reviewer.feature) and [`Core.feature`](Core.feature)
describe, in plain language, what each part of PhyslibFrontier does in each situation. They are written in
[Gherkin](https://cucumber.io/docs/gherkin/reference/): a `Feature`, grouped into `Rule`s, each holding
`Scenario`s of `Given` / `When` / `Then` steps.

They are also tests. [`gherkin.py`](gherkin.py) (no dependencies) turns each scenario into a unittest
test, and each part's `tests/test_behaviour.py` (`Writer/`, `Reviewer/`, `Core/`) has a small Python
function behind every step, which runs that part's real code. A step with no function behind it fails,
so nothing in a feature file is unchecked prose. They run in CI with the other tests.

The Arena shows these files on its *How it behaves* page (Explore menu), read from this folder of the
checkout it runs from, so the page changes when `main` does.

When a part's behaviour changes, change its feature file in the same pull request: add or change the
scenario, then its steps.

[`WriterCommands.toml`](WriterCommands.toml) is the writer's `work` commands at a glance: what each does
and when it stops, and which rules of `Writer.feature` test it. The Arena shows it above the writer's
scenarios; it is the only copy of that table. `Writer/tests/test_commands.py` checks that every option it
names is one the writer has, and every rule it names exists.
