"""The command line of domino-agui: `python -m domino_agui check <extra> [--strict]`.

    python -m domino_agui check langgraph            # on a laptop, in a workspace: what a Job finds for this Python's packages
    python -m domino_agui check crewai --strict      # in a Dockerfile, after the pip line: each difference fails the build

A Job of the Domino agent service checks the Environment's stack before the agent's code runs. This command does the same for the
packages of the Python that runs it, before any task runs:

- the Python's version (major.minor) against the stack's Python versions, stacks.PYTHONS;
- each package of the stack against the installed version: the exact pins of the extra in this library's installed metadata
  (stacks.pins), and the library itself, whose version is the stack's version. It compares distributions by their normalized names,
  and reads the first one on sys.path, as importlib.metadata.version() does. A package that isn't installed counts as a different
  version. A package that the stack hasn't got isn't looked at;
- then it imports the library's module of the framework (stacks.MODULES), so a framework or a bridge that doesn't import is found.

Each finding is one line, and its first word says what a Job does:

    ok       the Python, a named package, the other packages that agree, the module's import
    REFUSED  a named package (stacks.NAMED) differs, or the Python isn't one of the stack's: a Job refuses this
    WARNING  another package of the stack differs: a Job warns, and the run goes on
    FAILED   the module doesn't import: a Job's agent server fails at its start

The exit code is 1 when a line is REFUSED or FAILED, else 0. With --strict, a WARNING gives 1 too. A wrong command line (an unknown
extra, for example) gives 2. The command can't know which stacks a deployment accepts: a Job also needs the agent service to accept
this version of the library for the framework, on this Python.

The standard library only, until it imports the framework's module.
"""
import argparse
import importlib
import importlib.metadata
import platform
import sys

from . import __version__, stacks

LIBRARY = "domino-agui"


def _say(word, text):
    print(f"{word:<8} {text}")


def _and(items, word="and"):
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {word} {items[-1]}"


def _many(n, one, more):
    return f"{n} {one if n == 1 else more}"


def installed():
    """{normalized name: version} of this Python's distributions: for each name, the first one on sys.path."""
    found = {}
    for dist in importlib.metadata.distributions():
        try:
            name = dist.metadata["Name"]
        except Exception:   # a dist-info folder with no readable METADATA isn't a distribution that version() finds
            continue
        if name:
            found.setdefault(stacks.normalized(name), dist.version)
    return found


def _differs(name, have, want):
    return f"{name} is {have}, and the stack pins {want}" if have else f"{name} is not installed, and the stack pins {want}"


def check(extra, strict=False):
    """What a Job's stack check finds for this Python and the stack of `extra`, one line for each finding. -> the exit code"""
    python = f"{sys.version_info[0]}.{sys.version_info[1]}"
    dists = installed()
    version = dists.get(LIBRARY)
    pip = f'pip install "{LIBRARY}[{extra}]=={version or __version__}"'
    print(f"The stack check of {LIBRARY}[{extra}]=={version or __version__}, on the Python at {sys.executable} "
          f"(Python {platform.python_version()})\n")
    refused = warned = 0
    if version is None:
        _say("REFUSED", f"{LIBRARY} is not installed in this Python (it has no metadata of it), so a Job refuses this. Install the stack "
                        f"with {pip}")
        return _end(extra, python, version, pip, refused=1, warned=0, failed=False, strict=strict)

    pythons = stacks.PYTHONS[extra]
    if python in pythons:
        _say("ok", f"Python {python}, one of the stack's Python versions: {_and(pythons)}")
    else:
        refused += 1
        _say("REFUSED", f"Python {python}: the stack runs only on Python {_and(pythons)}, so a Job refuses this. Use Python "
                        f"{_and(pythons, 'or')}")

    try:
        pins = stacks.pins(extra)
    except ValueError as e:   # a release whose extra isn't exact pins: a Job reads no pin of it
        _say("REFUSED", f"{e}, so a Job refuses this")
        return _end(extra, python, version, pip, refused=refused + 1, warned=0, failed=False, strict=strict)
    named = stacks.NAMED[extra]
    unpinned = [n for n in named if n != LIBRARY and n not in pins]
    if unpinned:
        refused += 1
        _say("REFUSED", f"{LIBRARY} {version} has no pin for {_and(unpinned)} in the extra {extra}, so a Job can't compare "
                        f"{'it' if len(unpinned) == 1 else 'them'} and refuses this")
    pins = {**pins, LIBRARY: version}

    for name in (n for n in named if n in pins):
        have = dists.get(name)
        if have == pins[name]:
            _say("ok", f"{name} {have} (a named package)")
        else:
            refused += 1
            _say("REFUSED", f"{_differs(name, have, pins[name])}: a named package, so a Job refuses this")
    agree = 0
    for name in (n for n in pins if n not in named):
        have = dists.get(name)
        if have == pins[name]:
            agree += 1
        else:
            warned += 1
            _say("WARNING", f"{_differs(name, have, pins[name])}: a Job warns, and the run goes on")
    if agree:
        _say("ok", f"the {agree} other packages of the stack agree" if agree > 1 else "the 1 other package of the stack agrees")

    module = stacks.MODULES[extra]
    try:
        importlib.import_module(module)
        failed = False
        _say("ok", f"import {module}")
    except Exception as e:
        failed = True
        _say("FAILED", f"import {module}: {type(e).__name__}: {e}")
    return _end(extra, python, version, pip, refused, warned, failed, strict)


def _end(extra, python, version, pip, refused, warned, failed, strict):
    """The last lines: the result, the pip line when a package differs, and what the command can't know. -> the exit code"""
    print()
    if not (refused or warned):
        print("Each package of the stack agrees." if version else f"{LIBRARY} is not installed.")
    else:
        parts = [f"{_many(refused, 'difference', 'differences')} that a Job refuses"] if refused else []
        parts += [f"{_many(warned, 'difference', 'differences')} that a Job warns for"] if warned else []
        print(f"{' and '.join(parts)}. The stack's pip line: {pip}")
    if failed:
        print(f"{stacks.MODULES[extra]} doesn't import, so a Job's agent server fails at its start.")
    if strict and warned and not (refused or failed):
        print("With --strict, each difference fails this command.")
    print(f"This command can't know which stacks a deployment accepts: a Job also needs the agent service to accept {LIBRARY} "
          f"{version or __version__} for the framework, on Python {python}.")
    return 1 if refused or failed or (strict and warned) else 0


def main(argv=None):
    """`python -m domino_agui check <extra> [--strict]`. -> the exit code"""
    parser = argparse.ArgumentParser(prog="python -m domino_agui", description="The command line of domino-agui.")
    commands = parser.add_subparsers(dest="command", metavar="check", required=True)
    cmd = commands.add_parser("check", help="what a Job's stack check finds for this Python's packages",
                              description="Compares the packages of this Python with the stack of an extra of domino-agui, as a Job "
                                          "of the Domino agent service does, and imports the framework's module. It can't know "
                                          "which stacks a deployment accepts.")
    cmd.add_argument("extra", help=f"the stack's extra: {_and(stacks.PYTHONS, 'or')}")
    cmd.add_argument("--strict", action="store_true", help="each difference fails the command, a warning too (exit 1)")
    args = parser.parse_args(argv)
    if args.extra not in stacks.PYTHONS:
        cmd.error(f"{args.extra!r} is not an extra of {LIBRARY}: the extras are {_and(stacks.PYTHONS)}")
    return check(args.extra, args.strict)


if __name__ == "__main__":
    sys.exit(main())
