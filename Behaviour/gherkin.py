"""Run a Gherkin feature file (`Behaviour/<part>.feature`) as unittest tests, with no dependencies.

Each part of the system (Writer, Reviewer, Core) describes what it does in a feature file in this
folder: a `Feature`, grouped into `Rule`s, each holding `Scenario`s of `Given` / `When` / `Then` steps
(`And` and `But` repeat the step before). A test file registers a Python function for each step,
with a pattern in which `{name}` matches one value (quoted, or a single word or number), and calls
`load`, which makes one unittest test per scenario. A scenario passes when every step runs without
error. A step with no function behind it fails, so nothing in a feature file is unchecked prose.

    from gherkin import Steps, load
    steps = Steps()

    @steps.step('my claim on {kind} "{item}" lapsed')
    def lapsed(world, kind, item): ...

    load_tests = load(Path(__file__).with_name("..."), steps)   # the unittest hook

Each scenario gets a fresh `world` (a SimpleNamespace) that its steps share; `Background` steps
run first in every scenario of their feature or rule.
"""

from __future__ import annotations

import re
import types
import unittest
from dataclasses import dataclass, field
from pathlib import Path

KEYWORDS = ("Given", "When", "Then", "And", "But")


@dataclass
class Scenario:
    rule: str
    name: str
    line: int
    steps: list[tuple[int, str]] = field(default_factory=list)


def parse(text: str) -> tuple[str, list[Scenario]]:
    """The feature's name and its scenarios, each with its Background steps first."""
    feature, rule, scenarios = "", "", []
    background: dict[str, list[tuple[int, str]]] = {"": []}
    current: list[tuple[int, str]] | None = None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        keyword, _, rest = line.partition(":")
        if keyword == "Feature":
            feature, current = rest.strip(), None
        elif keyword == "Rule":
            rule, current = rest.strip(), None
            background[rule] = list(background[""])
        elif keyword == "Background":
            current = background.setdefault(rule, [])
        elif keyword in ("Scenario", "Example"):
            scenario = Scenario(rule, rest.strip(), number, list(background.get(rule, background[""])))
            scenarios.append(scenario)
            current = scenario.steps
        elif line.split(" ", 1)[0] in KEYWORDS:
            if current is None:
                raise ValueError(f"line {number}: a step outside a scenario or background")
            current.append((number, line.split(" ", 1)[1].strip()))
        # Anything else is a description, for people.
    return feature, scenarios


class Steps:
    """The step functions of one feature file."""

    def __init__(self):
        self.patterns: list[tuple[re.Pattern, object]] = []

    def step(self, pattern: str):
        regex = re.escape(pattern)
        regex = re.sub(r'"\\\{(\w+)\\\}"', r'"(?P<\1>[^"]*)"', regex)   # "{name}": anything in quotes
        regex = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^\\s\"]+)", regex)    # {name}: one word or number
        compiled = re.compile(f"^{regex}$")

        def register(function):
            self.patterns.append((compiled, function))
            return function
        return register

    def run(self, world, text: str) -> None:
        for pattern, function in self.patterns:
            found = pattern.match(text)
            if found:
                function(world, **found.groupdict())
                return
        raise AssertionError(f"Undefined step (no function matches it): {text}")


def load(feature_path: Path, steps: Steps, setup=None):
    """The unittest `load_tests` hook: one test per scenario of the feature file. `setup(world)`, if
    given, prepares each scenario's world."""
    feature, scenarios = parse(feature_path.read_text(encoding="utf-8"))

    def make(scenario: Scenario):
        def test(self):
            world = types.SimpleNamespace()
            if setup:
                setup(world)
            for number, text in scenario.steps:
                try:
                    steps.run(world, text)
                except AssertionError as error:
                    raise AssertionError(f"{feature_path.name}:{number}: {text}\n{error}") from None
        test.__doc__ = f"{scenario.rule}: {scenario.name}" if scenario.rule else scenario.name
        return test

    names: set[str] = set()
    methods = {}
    for scenario in scenarios:
        name = "test_" + re.sub(r"\W+", "_", f"{scenario.rule} {scenario.name}".lower()).strip("_")
        while name in names:
            name += "_"
        names.add(name)
        methods[name] = make(scenario)
    case = type(re.sub(r"\W+", "", feature.title()) or "Feature", (unittest.TestCase,), methods)

    def load_tests(loader, tests, pattern):
        suite = unittest.TestSuite()
        suite.addTests(loader.loadTestsFromTestCase(case))
        return suite
    return load_tests
