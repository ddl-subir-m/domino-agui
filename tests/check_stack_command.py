"""The check command, `python -m domino_agui check <extra> [--strict]`. A person runs it on a laptop, in a workspace or in a Dockerfile,
and sees what the stack check of a Job of the Domino agent service finds for the packages of that Python, before any task runs. This
check runs the command as a process, on the Python of a new venv. The venv has this installed package (a copy of the files that pip
installed from the wheel, by the package's RECORD), and a written METADATA for each package of a stack: at its lock's version
(stacks/<extra>.lock), at another version, or not there. Stand-ins of the SDKs let the loop's module import:

    NAMED    the package's data: the named packages of each stack, as the agent server's GET /health reports them, and the module
             of each stack's framework. Each named package besides the library has a pin in the installed extra
    PASS     the loop stack at its lock's versions: exit 0, each package agrees, the module imports, and the text says that the
             command can't know which stacks a deployment accepts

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
    sys.exit(f"FAIL the installed domino-agui has no files of its own (an editable install?): install it with pip install . ({LIB._path})")
WORK = Path(tempfile.mkdtemp(prefix="check-command-"))
# The loop's module imports AsyncAnthropic and AsyncOpenAI: these stand-ins have them
STUBS = {"loop": {"openai/__init__.py": "class AsyncOpenAI:\n    pass\n", "anthropic/__init__.py": "class AsyncAnthropic:\n    pass\n"}}
print(f"domino_agui {domino_agui.__version__} from {Path(domino_agui.__file__).resolve().parent}, Python {PY}, the repo {ROOT}\n")


def write_dist(site, name, version):
    """A distribution's dist-info folder with only its METADATA: what importlib.metadata reads."""
    folder = site / f"{name.replace('-', '_')}-{version}.dist-info"
    folder.mkdir()
    (folder / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")


def venv(extra, change=None, gone=(), stubs=True):
    """A new venv with this package and the packages of `extra`'s lock, each at its version, or at the version in `change`
    ({name: version}, also a package that the lock hasn't got), and with no METADATA for each name in `gone`. -> its Python"""
    root = Path(tempfile.mkdtemp(prefix=f"{extra}-", dir=WORK))
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root)], check=True)
    python = root / "bin" / "python"
    site = Path(subprocess.run([str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                               capture_output=True, text=True, check=True).stdout.strip())
    for f in FILES:
        (site / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(LIB.locate_file(f), site / f)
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

shutil.rmtree(WORK, ignore_errors=True)
print("\nall checks passed" if not failed else f"\n{len(failed)} failed: {failed}")
sys.exit(1 if failed else 0)
