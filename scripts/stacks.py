"""The stacks' generator: it makes the lock of each extra, and the extras in pyproject.toml from the locks. It also verifies a built
package's extras against the locks.

  python scripts/stacks.py lock [--extra NAME] [--python 3.12,3.13] [--check]
  python scripts/stacks.py verify [--wheel FILE]

lock     resolves each stack (STACKS: its top-level requirements) with uv, for x86_64 Linux, as of the stack's date, on each Python
         version of the stack (domino_agui/stacks.py, PYTHONS). The lock must be the same on each one: a Python version where it is
         not, or where the stack does not resolve, stops it, and the text names the version and the difference. Then it writes
         stacks/<extra>.lock and the [project.optional-dependencies] table of pyproject.toml. With --check it writes nothing, and fails
         when a committed lock or the table differs. --extra takes one stack; --python takes other Python versions, for a try.
verify   reads the METADATA of the installed domino-agui, or of a wheel, and fails when its extras differ from the locks: an extra
         with no lock, a lock with no extra, a requirement outside an extra, a requirement that is not an exact pin with only the extra
         as marker, or a pin that differs from the lock. The library's check (tests/check_stacks.py) runs it on the installed package.

lock needs uv on the PATH and the index; verify needs only the standard library. To change a stack: change its requirements (or its
date) in STACKS, run lock, and commit the locks and pyproject.toml.
"""
import argparse
import difflib
import importlib.metadata
import importlib.util
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCKS = ROOT / "stacks"
PYPROJECT = ROOT / "pyproject.toml"
PLATFORM = "x86_64-manylinux_2_28"   # Domino's nodes: x86_64 Linux


def _load_stacks():
    """domino_agui/stacks.py of this checkout, alone (it imports only the standard library), so that the generator doesn't need the
    package installed and always reads the checkout's Python versions."""
    spec = importlib.util.spec_from_file_location("_checkout_stacks", ROOT / "domino_agui" / "stacks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stacks = _load_stacks()

# Each stack's top-level requirements, and the date of the index that it resolves at, so that a run again gives the same lock. The lock
# picks the version of each other package. domino-agui has no line: the install line gives the library's version
STACKS = {
    "langgraph": {"date": "2026-10-22T00:00:00Z",
                  "requirements": ["langgraph==1.2.16", "ag-ui-langgraph[fastapi]==0.0.47", "ag-ui-protocol==1.0.0", "langchain-openai==1.7.2",
                                   "langchain-anthropic==1.7.6", "langchain-mcp-adapters==0.3.2", "langgraph-checkpoint-sqlite==3.1.2",
                                   "uvicorn==0.54.0"]},
    # litellm 1.106.0 to 1.106.2 import mcp 2.x types on every completion with tools, and crewai pins mcp~=1.28.1, so the bridge's own
    # pattern (acompletion with tools, then copilotkit_stream) fails with an ImportError: 1.105.3 doesn't
    "crewai": {"date": "2026-10-22T00:00:00Z",
               "requirements": ["crewai[anthropic]==1.15.28", "ag-ui-crewai==1.0.0", "ag-ui-protocol==1.0.0", "litellm==1.105.3"]},
    # tiktoken, as the other two stacks have it, for a library that counts tokens
    "loop": {"date": "2026-10-22T00:00:00Z", "requirements": ["openai==3.36.0", "anthropic==2.1.0", "tiktoken==0.14.0"]},
}
TABLE = "[project.optional-dependencies]"
TABLE_HEAD = [TABLE,
              "# Each extra is a stack: each package of a framework agent's stack, at one exact version, as stacks/<extra>.lock has it.",
              "# Made by scripts/stacks.py lock: don't edit it here."]


class Failed(Exception):
    """A step that stops the command; the message says why."""


def _pins_of(text):
    """The pins of a lock's text: its lines that aren't a comment or blank."""
    return [x.strip() for x in text.splitlines() if x.strip() and not x.startswith("#")]


def resolve(extra, python):
    """The stack resolved for x86_64 Linux and one Python version: its pins, sorted as uv writes them. Failed when it doesn't resolve."""
    uv = shutil.which("uv")
    if not uv:
        raise Failed("the generator needs uv on the PATH: pip install uv")
    stack = STACKS[extra]
    done = subprocess.run([uv, "pip", "compile", "-", "--python-version", python, "--python-platform", PLATFORM,
                           "--exclude-newer", stack["date"], "--no-annotate", "--no-header", "--quiet"],
                          input="\n".join(stack["requirements"]) + "\n", capture_output=True, text=True)
    if done.returncode:
        raise Failed(f"the stack {extra} does not resolve on Python {python}:\n{done.stderr.strip()[-2500:]}")
    return _pins_of(done.stdout)


def lock_text(extra, pins):
    """A lock file's text: two comment lines, then one exact pin on each line."""
    return "\n".join([f"# The stack of domino-agui's extra {extra}: each package at one exact version, for x86_64 Linux.",
                      f"# Made by scripts/stacks.py lock, which resolves it as of {STACKS[extra]['date'][:10]} on each Python version "
                      "of the stack. Don't edit it.",
                      *pins]) + "\n"


def table(locks):
    """pyproject.toml's [project.optional-dependencies] table, from {extra: its pins}, in STACKS's order."""
    lines = list(TABLE_HEAD)
    for extra in STACKS:
        lines += [f"{extra} = [", *(f'    "{p}",' for p in locks[extra]), "]"]
    return "\n".join(lines) + "\n"


def with_table(text, new):
    """pyproject.toml's text with the table `new` in place of its [project.optional-dependencies] table, or before [project.urls]."""
    if TABLE in text:
        return re.sub(rf"^{re.escape(TABLE)}\n.*?(?=^\[)", lambda _: new + "\n", text, count=1, flags=re.M | re.S)
    if "\n[project.urls]" not in text:
        raise Failed(f"{PYPROJECT} has no [project.urls] table to put the extras before")
    return text.replace("\n[project.urls]", "\n" + new + "\n[project.urls]", 1)


def _diff(old, new, name):
    return "".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True), f"{name} (committed)",
                                        f"{name} (made now)", n=0))


def lock(extras, pythons=None, check=False):
    """The lock command; returns its exit code, and prints what it did or each failure."""
    failures, locks = [], {}
    for extra in extras:
        versions = pythons or stacks.PYTHONS[extra]
        try:
            made = {python: resolve(extra, python) for python in versions}
        except Failed as e:
            failures.append(str(e))
            continue
        first = versions[0]
        for python in versions[1:]:
            if made[python] != made[first]:
                failures.append(f"the stack {extra} resolves to another lock on Python {python} than on Python {first}, so it can't name "
                                f"Python {python}:\n" + "\n".join(difflib.unified_diff(made[first], made[python], f"Python {first}",
                                                                                       f"Python {python}", n=0, lineterm="")))
        if not any(f.startswith(f"the stack {extra} ") for f in failures):
            locks[extra] = made[first]
            print(f"{extra}: {len(made[first])} pins, the same on Python {', '.join(versions)}")
    if failures:
        print("\n\n".join(failures))
        return 1
    for extra, pins in locks.items():
        path, text = LOCKS / f"{extra}.lock", lock_text(extra, pins)
        old = path.read_text() if path.is_file() else ""
        if check and old != text:
            failures.append(f"stacks/{extra}.lock differs from what the generator makes: run scripts/stacks.py lock\n"
                            + _diff(old, text, f"stacks/{extra}.lock"))
        elif check:
            print(f"stacks/{extra}.lock: the same")
        elif old != text:
            LOCKS.mkdir(exist_ok=True)
            path.write_text(text)
            print(f"stacks/{extra}.lock: written")
    every = {extra: _pins_of((LOCKS / f"{extra}.lock").read_text()) if (LOCKS / f"{extra}.lock").is_file() else None for extra in STACKS}
    if check:
        every.update({e: p for e, p in locks.items()})
    if None in every.values():
        failures.append(f"no lock yet for {', '.join(e for e, p in every.items() if p is None)}: run scripts/stacks.py lock")
    else:
        old = PYPROJECT.read_text()
        new = with_table(old, table(every))
        if check and old != new:
            failures.append("the extras in pyproject.toml differ from the locks: run scripts/stacks.py lock\n" + _diff(old, new, "pyproject.toml"))
        elif check:
            print("pyproject.toml: the extras are the locks")
        elif old != new:
            PYPROJECT.write_text(new)
            print("pyproject.toml: the extras written")
    if failures:
        print("\n\n".join(failures))
        return 1
    return 0


def metadata(wheel=None):
    """The METADATA text of a wheel, or of the installed domino-agui."""
    if wheel is None:
        try:
            return importlib.metadata.distribution("domino-agui").read_text("METADATA")
        except importlib.metadata.PackageNotFoundError:
            raise Failed(f"domino-agui is not installed in this Python ({sys.executable}): pip install . first, or give --wheel") from None
    with zipfile.ZipFile(wheel) as z:
        names = [n for n in z.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", n)]
        if len(names) != 1:
            raise Failed(f"{wheel} has no single .dist-info/METADATA")
        return z.read(names[0]).decode()


def verify(wheel=None):
    """The verify command; returns its exit code, and prints the result or each failure."""
    text = metadata(wheel)
    where = wheel or "the installed domino-agui"
    provided = set(re.findall(r"^Provides-Extra: *(\S+) *$", text, re.M))
    requires = re.findall(r"^Requires-Dist: *(.+?) *$", text, re.M)
    locks = {f.stem: dict(p.split("==") for p in _pins_of(f.read_text())) for f in sorted(LOCKS.glob("*.lock"))}
    failures = []
    if set(locks) != set(STACKS):
        failures.append(f"stacks/ has locks for {sorted(locks)}, and the stacks are {list(STACKS)}")
    failures += [f"an extra with no lock: {e}" for e in sorted(provided - set(locks))]
    failures += [f"a stack with no extra: {e} (stacks/{e}.lock)" for e in sorted(set(locks) - provided)]
    failures += [f"a requirement outside an extra, so a plain install brings it: {r!r}" for r in requires
                 if not re.search(r"""\bextra\s*==""", r.partition(";")[2])]
    for extra in sorted(provided & set(locks)):
        try:
            pins = stacks.pins(extra, requires) if extra in stacks.PYTHONS else {}
        except ValueError as e:
            failures.append(str(e))
            continue
        want = {stacks.normalized(d): v for d, v in locks[extra].items()}
        failures += [f"the extra {extra} has no pin for {d}=={v}, which stacks/{extra}.lock has" for d, v in sorted(want.items())
                     if d not in pins]
        failures += [f"the extra {extra} pins {d}=={pins[d]}, and stacks/{extra}.lock has {d}=={v}" for d, v in sorted(want.items())
                     if d in pins and pins[d] != v]
        failures += [f"the extra {extra} pins {d}=={v}, which stacks/{extra}.lock hasn't got" for d, v in sorted(pins.items())
                     if d not in want]
    if failures:
        print(f"{where}: its extras differ from the locks in stacks/:\n" + "\n".join(f"  {f}" for f in failures))
        return 1
    print(f"{where}: each extra is its lock, with exact pins only: "
          + ", ".join(f"{e} {len(locks[e])} pins" for e in STACKS))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="stacks.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    lk = sub.add_parser("lock", help="make the locks and the extras")
    lk.add_argument("--extra", choices=list(STACKS))
    lk.add_argument("--python", help="other Python versions than the stack's, comma-separated (a try: with --check)")
    lk.add_argument("--check", action="store_true", help="write nothing; fail when a committed lock or the extras differ")
    vf = sub.add_parser("verify", help="verify a package's extras against the locks")
    vf.add_argument("--wheel", help="a wheel; else the installed domino-agui")
    a = ap.parse_args(argv)
    try:
        if a.command == "lock":
            pythons = tuple(p.strip() for p in a.python.split(",")) if a.python else None
            if pythons and not a.check:
                ap.error("--python is a try: give --check too, so that no lock is written for Python versions that the stack doesn't name")
            return lock([a.extra] if a.extra else list(STACKS), pythons, a.check)
        return verify(a.wheel)
    except Failed as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
