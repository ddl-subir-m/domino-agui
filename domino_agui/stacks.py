"""The stacks: one extra of this package for each framework. A stack is the complete set of packages that a framework agent runs with,
each at one exact version, and the Domino agent service runs an agent on it:

    pip install "domino-agui[langgraph]==0.4.0"      # LangGraph, domino_agui.langgraph
    pip install "domino-agui[crewai]==0.4.0"         # CrewAI, domino_agui.crewai
    pip install "domino-agui[loop]==0.4.0"           # the hand-written agent's loop, domino_agui.loop

Each extra pins each package of its stack at one exact version, with no marker other than the extra: the lines of the repo's
stacks/<extra>.lock, which scripts/stacks.py makes. The library's own version is the version of the install line, so an extra doesn't
name domino-agui. A plain `pip install domino-agui` brings no other package.

    stacks.PYTHONS["crewai"]     # ("3.12", "3.13"): the Python versions that the stack resolves on, with the same pins
    stacks.NAMED["crewai"]       # ("crewai", "ag-ui-crewai", ...): the stack's named packages
    stacks.MODULES["crewai"]     # "domino_agui.crewai": the library's module of the stack's framework
    stacks.pins("crewai")        # {"crewai": "1.15.28", ...}: the extra's pins in the installed package's metadata

`python -m domino_agui check <extra>` uses them: it compares the packages of the Python that runs it with the stack, as a Job of the
Domino agent service does. The standard library only, and nothing is imported with the core.
"""
import re

# The Python versions (major.minor) of each stack: its pins resolve to the same set on each one, and the Domino agent service's suite
# passed on each one. The CI installs each extra on each of them
PYTHONS = {
    "langgraph": ("3.12", "3.13", "3.14"),
    "crewai": ("3.12", "3.13"),   # ag-ui-crewai allows no Python 3.14
    "loop": ("3.12", "3.13", "3.14"),
}

# The named packages of each stack: the framework, its AG-UI bridge, the model SDKs and this library, in the order that the agent
# server's GET /health reports them. A Job of the Domino agent service refuses a stack where one of them has another version, and warns
# for another package of the stack. The agent service has its own list, and its list is the rule: a check in its repo compares the
# two. This library has no pin in its extra: its version is the stack's version
NAMED = {
    "langgraph": ("langgraph", "ag-ui-langgraph", "ag-ui-protocol", "langchain-core", "langchain-openai", "langchain-anthropic",
                  "langchain-mcp-adapters", "langgraph-checkpoint-sqlite", "openai", "anthropic", "domino-agui"),
    "crewai": ("crewai", "ag-ui-crewai", "ag-ui-protocol", "litellm", "openai", "anthropic", "domino-agui"),
    "loop": ("domino-agui", "openai", "anthropic"),
}

# The library's module of each stack's framework: the module that an agent's entry point imports
MODULES = {"langgraph": "domino_agui.langgraph", "crewai": "domino_agui.crewai", "loop": "domino_agui.loop"}

_EXTRA = re.compile(r"""\bextra\s*==\s*["']([^"']+)["']""")
_ONLY_EXTRA = re.compile(r"""\s*extra\s*==\s*["']([^"']+)["']\s*""")
_PIN = re.compile(r"\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*==\s*([A-Za-z0-9][A-Za-z0-9.+!_-]*)\s*")


def normalized(name):
    """A distribution's name as pip compares it: lowercase, with each run of -, _ and . as one -."""
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(extra, requires=None):
    """The exact pins of one extra: {normalized distribution name: version}.

    `requires` is the Requires-Dist lines to read, else the installed domino-agui's. A ValueError names an unknown extra (with the
    three), and each requirement of the extra that isn't an exact pin of one distribution (name==version, no extras of its own, no
    wildcard) or has a marker other than the extra. A requirement of another extra, or of no extra, isn't read."""
    if extra not in PYTHONS:
        raise ValueError(f"{extra!r} is not an extra of domino-agui: the extras are {', '.join(PYTHONS)}")
    if requires is None:
        import importlib.metadata
        requires = importlib.metadata.requires("domino-agui") or []
    found, bad = {}, []
    for line in requires:
        requirement, _, marker = line.partition(";")
        if extra not in _EXTRA.findall(marker):
            continue
        only, pin = _ONLY_EXTRA.fullmatch(marker), _PIN.fullmatch(requirement)
        if not (only and pin):
            bad.append(line.strip())
            continue
        found[normalized(pin.group(1))] = pin.group(2)
    if bad:
        raise ValueError(f"the extra {extra!r} has requirements that are not an exact pin with only the extra as marker: "
                         + "; ".join(repr(b) for b in bad))
    return found
