"""The check command, `python -m domino_agui check <extra> [--strict]`. A person runs it on a laptop, in a workspace or in a Dockerfile,
and sees what the stack check of a Job of the Domino agent service finds for the packages of that Python, before any task runs. This
check runs the command as a process, on the Python of a new venv. The venv has this installed package (a copy of the files that pip
installed from the wheel, by the package's RECORD), and a written METADATA for each package of a stack: at its lock's version
(stacks/<extra>.lock), at another version, or not there. Stand-ins of the SDKs let the loop's module import:

    NAMED    the package's data: the named packages of each stack, as the agent server's GET /health reports them, and the module
             of each stack's framework. Each named package besides the library has a pin in the installed extra
    PASS     the loop stack at its lock's versions: exit 0, each package agrees, the module imports, and the text says that the
             command can't know which stacks a deployment accepts. A package that the stack hasn't got isn't looked at, and a
             distribution is compared by its normalized name
    REFUSE   a named package at another version, or not installed: exit 1, and the line names it, both versions and what a Job does
    WARN     another package of the stack at another version, or not installed: exit 0 with a warning line; --strict gives exit 1
    IMPORT   the stack's packages with no framework code: the module's import fails, exit 1
    PYTHON   a stack on a Python that it doesn't name (crewai on 3.14, each stack on 3.10 and 3.11): exit 1, and the line names the
             good versions. On 3.12 and 3.13 each stack names the Python, so the part is skipped: the CI runs this check on 3.10 to 3.14
    USAGE    an unknown extra, or no command: exit 2, and the error names the three extras
    BROKEN   the library's files with no metadata, and an extra with no pin for a named package: exit 1

Standard library only. It reads the repo's stacks/ next to it, and the installed package (installed from a wheel, not with -e).

  pip install .
  python tests/check_stack_command.py
"""
import importlib.metadata
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import domino_agui
from domino_agui import stacks

ROOT = Path(__file__).resolve().parents[1]
PY = f"{sys.version_info.major}.{sys.version_info.minor}"
failed = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        failed.append(name)


def lock_pins(extra):
    """{name: version} of stacks/<extra>.lock: the stack's pins, from the repo (not from the installed package)."""
    lines = (ROOT / "stacks" / f"{extra}.lock").read_text().splitlines()
    return dict(x.strip().split("==") for x in lines if x.strip() and not x.startswith("#"))


LIB = importlib.metadata.distribution("domino-agui")
FILES = [f for f in LIB.files or [] if not f.as_posix().startswith("..") and "__pycache__" not in f.parts]
if "domino_agui/__init__.py" not in {f.as_posix() for f in FILES}:
    sys.exit(f"FAIL the installed domino-agui has no files of its own (an editable install?): install it with pip install . ({LIB.locate_file('')})")
WORK = Path(tempfile.mkdtemp(prefix="check-command-"))
# The loop's module imports AsyncAnthropic and AsyncOpenAI: these stand-ins have them
STUBS = {"loop": {"openai/__init__.py": "class AsyncOpenAI:\n    pass\n", "anthropic/__init__.py": "class AsyncAnthropic:\n    pass\n"}}
print(f"domino_agui {domino_agui.__version__} from {Path(domino_agui.__file__).resolve().parent}, Python {PY}, the repo {ROOT}\n")


def write_dist(site, name, version):
    """A distribution's dist-info folder with only its METADATA: what importlib.metadata reads."""
    folder = site / f"{name.replace('-', '_')}-{version}.dist-info"
    folder.mkdir()
    (folder / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")


def venv(extra, change=None, gone=(), stubs=True, library=lambda text: text):
    """A new venv with this package and the packages of `extra`'s lock, each at its version, or at the version in `change`
    ({name: version}, also a package that the lock hasn't got), and with no METADATA for each name in `gone`. `library` changes the
    text of this package's METADATA (None: no dist-info of this package, only its files). -> its Python"""
    root = Path(tempfile.mkdtemp(prefix=f"{extra}-", dir=WORK))
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root)], check=True)
    python = root / "bin" / "python"
    site = Path(subprocess.run([str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                               capture_output=True, text=True, check=True).stdout.strip())
    for f in FILES:
        if library is None and f.parts[0].endswith(".dist-info"):
            continue
        (site / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(LIB.locate_file(f), site / f)
        if library is not None and f.parts[0].endswith(".dist-info") and f.name == "METADATA":
            (site / f).write_text(library((site / f).read_text()))
    for name, version in {**lock_pins(extra), **(change or {})}.items():
        if name not in gone:
            write_dist(site, name, version)
    for path, text in (STUBS.get(extra, {}) if stubs else {}).items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text)
    return python


def command(python, *args):
    """python -m domino_agui <args>, as a person runs it, from a folder with no package in it. -> (exit code, its output)"""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "AGENT_FRAMEWORK")}
    done = subprocess.run([str(python), "-m", "domino_agui", *args], capture_output=True, text=True, cwd=WORK, env=env, timeout=120)
    return done.returncode, done.stdout + done.stderr


# --- NAMED: the package's data
GET_HEALTH = {   # the packages that each agent server's GET /health reports, in its order
    "langgraph": ("langgraph", "ag-ui-langgraph", "ag-ui-protocol", "langchain-core", "langchain-openai", "langchain-anthropic",
                  "langchain-mcp-adapters", "langgraph-checkpoint-sqlite", "openai", "anthropic", "domino-agui"),
    "crewai": ("crewai", "ag-ui-crewai", "ag-ui-protocol", "litellm", "openai", "anthropic", "domino-agui"),
    "loop": ("domino-agui", "openai", "anthropic"),
}
check("NAMED stacks.NAMED: the named packages of each stack, as each agent server's GET /health reports them (11, 7 and 3)",
      getattr(stacks, "NAMED", None) == GET_HEALTH, getattr(stacks, "NAMED", None))
check("NAMED stacks.MODULES: the library's module of each stack's framework",
      getattr(stacks, "MODULES", None) == {"langgraph": "domino_agui.langgraph", "crewai": "domino_agui.crewai", "loop": "domino_agui.loop"},
      getattr(stacks, "MODULES", None))
unpinned = {e: [n for n in GET_HEALTH[e] if n != "domino-agui" and n not in stacks.pins(e)] for e in GET_HEALTH}
check("NAMED each named package besides domino-agui has a pin in the installed extra", not any(unpinned.values()), unpinned)

# --- PASS: the stack at its lock's versions
if PY not in stacks.PYTHONS["loop"]:
    print(f"\nskip PASS: Python {PY} isn't one of the loop stack's ({', '.join(stacks.PYTHONS['loop'])})")
else:
    code, out = command(venv("loop"), "check", "loop")
    check("PASS the loop stack at its lock's versions: exit 0", code == 0, f"exit {code}: {out}")
    check("PASS the text names the stack and the Python",
          f'domino-agui[loop]=={domino_agui.__version__}' in out and f"Python {PY}" in out, out)
    check("PASS each named package agrees, with its version (domino-agui, openai 3.36.0, anthropic 2.1.0)",
          f"ok       domino-agui {domino_agui.__version__}" in out and "ok       openai 3.36.0" in out
          and "ok       anthropic 2.1.0" in out, out)
    check("PASS the other 21 packages of the stack agree", "ok       the 21 other packages of the stack agree" in out, out)
    check("PASS the loop's module imports", "ok       import domino_agui.loop" in out, out)
    check("PASS the text says that each package of the stack agrees", "Each package of the stack agrees." in out, out)
    check("PASS the text says that the command can't know which stacks a deployment accepts",
          "This command can't know which stacks a deployment accepts" in out, out)
    check("PASS no line is a difference", not any(w in out for w in ("REFUSED", "WARNING", "FAILED")), out)
    code, out = command(venv("loop", change={"rich": "14.0.0"}), "check", "loop", "--strict")
    check("PASS a package that the stack hasn't got isn't looked at: exit 0, with --strict too", code == 0 and "rich" not in out,
          f"exit {code}: {out}")
    code, out = command(venv("loop", change={"Typing_Extensions": "4.16.0"}, gone=("typing-extensions",)), "check", "loop", "--strict")
    check("PASS a distribution is compared by its normalized name (Typing_Extensions is typing-extensions)", code == 0, f"exit {code}: {out}")

# --- REFUSE: a named package at another version, or not installed
python = venv("loop", change={"openai": "3.35.0"})
code, out = command(python, "check", "loop")
check("REFUSE a named package at another version: exit 1", code == 1, f"exit {code}: {out}")
check("REFUSE the line names the package, both versions and what a Job does",
      "REFUSED  openai is 3.35.0, and the stack pins 3.36.0: a named package, so a Job refuses this" in out, out)
check("REFUSE the other named packages still agree, and the text gives the stack's pip line",
      "ok       anthropic 2.1.0" in out and f'pip install "domino-agui[loop]=={domino_agui.__version__}"' in out
      and ("1 difference" if PY in stacks.PYTHONS["loop"] else "2 differences") + " that a Job refuses" in out, out)
code, out = command(venv("loop", gone=("anthropic",)), "check", "loop")
check("REFUSE a named package that isn't installed is a different version: exit 1, and the line says so",
      code == 1 and "REFUSED  anthropic is not installed, and the stack pins 2.1.0: a named package, so a Job refuses this" in out,
      f"exit {code}: {out}")

# --- WARN: another package of the stack at another version, or not installed
if PY not in stacks.PYTHONS["loop"]:
    print(f"\nskip WARN: Python {PY} isn't one of the loop stack's, so a Job refuses it anyway")
else:
    python = venv("loop", change={"pydantic": "2.13.0"}, gone=("tiktoken",))
    code, out = command(python, "check", "loop")
    check("WARN another package of the stack at another version, and one that isn't installed: exit 0", code == 0, f"exit {code}: {out}")
    check("WARN each one is a warning line with both versions and what a Job does",
          "WARNING  pydantic is 2.13.0, and the stack pins 2.14.1: a Job warns, and the run goes on" in out
          and "WARNING  tiktoken is not installed, and the stack pins 0.14.0: a Job warns, and the run goes on" in out, out)
    check("WARN the other 19 packages agree, and the text counts the warnings",
          "ok       the 19 other packages of the stack agree" in out and "2 differences that a Job warns for" in out
          and "REFUSED" not in out, out)
    code, out = command(python, "check", "loop", "--strict")
    check("WARN with --strict, a warning gives exit 1, and the text says why",
          code == 1 and "WARNING  pydantic is 2.13.0" in out and "With --strict, each difference fails this command." in out,
          f"exit {code}: {out}")

# --- IMPORT: the framework's module doesn't import
python = venv("langgraph")
code, out = command(python, "check", "langgraph")
check("IMPORT the LangGraph stack's packages with no LangGraph code: exit 1, the import fails, and the line names the package that is "
      "missing", code == 1 and "FAILED   import domino_agui.langgraph: ImportError: " in out and "langgraph" in out.split("FAILED")[1]
      and "domino_agui.langgraph doesn't import, so a Job's agent server fails at its start." in out, f"exit {code}: {out}")
check("IMPORT the 11 named packages of the LangGraph stack and its 65 other packages agree",
      out.count("(a named package)") == 11 and "ok       the 65 other packages of the stack agree" in out
      and "langgraph-checkpoint-sqlite 3.1.2 (a named package)" in out, out)

# --- PYTHON: a Python that the stack doesn't name
GOOD = {"langgraph": "3.12, 3.13 and 3.14", "crewai": "3.12 and 3.13", "loop": "3.12, 3.13 and 3.14"}
other = next((e for e in ("crewai", "loop") if PY not in stacks.PYTHONS[e]), None)
if other is None:
    print(f"\nskip PYTHON: each stack names Python {PY} (the CI runs this check on 3.10 to 3.14)")
else:
    code, out = command(venv(other), "check", other)
    check(f"PYTHON the {other} stack on Python {PY}: exit 1, and the line names the good versions",
          code == 1 and f"REFUSED  Python {PY}: the stack runs only on Python {GOOD[other]}, so a Job refuses this" in out,
          f"exit {code}: {out}")

# --- USAGE: a wrong command line
python = venv("loop")
code, out = command(python, "check", "autogen")
check("USAGE an unknown extra: exit 2, and the error names it and the three extras",
      code == 2 and "'autogen' is not an extra of domino-agui: the extras are langgraph, crewai and loop" in out, f"exit {code}: {out}")
code, out = command(python, "check", "domino-agui")
check("USAGE the framework's name domino-agui isn't an extra: exit 2, and the error names the three extras",
      code == 2 and "the extras are langgraph, crewai and loop" in out, f"exit {code}: {out}")
code, out = command(python)
check("USAGE no command: exit 2, and the usage names check", code == 2 and "check" in out, f"exit {code}: {out}")

# --- BROKEN: no library metadata, or an extra with no pin for a named package
code, out = command(venv("loop", library=None), "check", "loop")
check("BROKEN the library's files with no metadata (not installed with pip): exit 1, and the line says that a Job refuses this",
      code == 1 and "REFUSED  domino-agui is not installed in this Python" in out and "so a Job refuses this" in out
      and "This command can't know which stacks a deployment accepts" in out, f"exit {code}: {out}")
code, out = command(venv("loop", library=lambda text: text.replace('Requires-Dist: openai==3.36.0; extra == "loop"\n', "")),
                    "check", "loop")
check("BROKEN an extra with no pin for a named package: exit 1, and the line names it",
      code == 1 and f"REFUSED  domino-agui {domino_agui.__version__} has no pin for openai in the extra loop" in out, f"exit {code}: {out}")

shutil.rmtree(WORK, ignore_errors=True)
print("\nall checks passed" if not failed else f"\n{len(failed)} failed: {failed}")
sys.exit(1 if failed else 0)
