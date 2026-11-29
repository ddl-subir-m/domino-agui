"""The stacks: one extra of this package for each framework, `langgraph`, `crewai` and `loop` (the hand-written agent). Each extra pins
each package of its stack at one exact version: the lines of stacks/<extra>.lock, which scripts/stacks.py makes. A plain install keeps
zero dependencies. This check reads the installed package's metadata, which is what pip reads:

    PLAIN    a plain install brings no other package: the metadata has no requirement outside an extra
    EXTRAS   the metadata's extras are the three stacks, and each one's requirements are its lock's lines, each an exact pin whose only
             marker is the extra (scripts/stacks.py verify)
    VERIFY   scripts/stacks.py verify fails, and names the difference, for a wheel whose extras differ from the locks: a pin at another
             version, a pin that is gone, a package that the lock hasn't got, a requirement that isn't an exact pin, a marker besides
             the extra, an extra that has no lock, a stack with no extra, a requirement outside an extra
    PINS     domino_agui.stacks.pins(extra) gives the installed extra's pins; an unknown extra is a ValueError that names the three
    CI       the CI installs each extra on each Python version of its stack (domino_agui.stacks.PYTHONS), and runs the generator

Two slow parts need the network, so they run only when asked:

    STACK_INSTALL=<extra>  INSTALL  builds the wheel from the checkout, installs the extra from it into a new venv of this Python with
                                    pip and the index, and finds the lock's set: each lock line at its version, domino-agui at the
                                    wheel's version, and nothing else. No package is built from source, and pip check finds nothing.
                                    In the venv, python -m domino_agui check <extra> --strict exits 0: each package agrees, and the
                                    framework's module imports. This Python must be one of the stack's
    STACK_LOCK=1           LOCK     the generator (scripts/stacks.py lock, with uv) makes the same locks and the same extras again, from
                                    a copy of the checkout. It gives the same lock on each Python version of each stack, and refuses a
                                    Python version where the lock is not the same or the stack does not resolve. lock --check fails
                                    when a committed lock, or the extras in pyproject.toml, differ from what it makes

Standard library only. It reads the repo's stacks/ and scripts/ next to it, and the installed package.

  pip install .
  python tests/check_stacks.py
  STACK_INSTALL=langgraph python tests/check_stacks.py      # on Linux, with the index
  STACK_LOCK=1 python tests/check_stacks.py                 # with uv on the PATH and the index
"""
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import domino_agui
from domino_agui import stacks

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "stacks.py"
EXTRA_MARKER = re.compile(r"""\bextra\s*==\s*["']([^"']+)["']""")
failed = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        failed.append(name)


def script(*args, script_path=SCRIPT, timeout=600):
    """Runs scripts/stacks.py (or a copy of it) with this Python, as a person runs it; returns its exit code and its output."""
    done = subprocess.run([sys.executable, "-I", str(script_path), *args], capture_output=True, text=True, timeout=timeout)
    return done.returncode, done.stdout + done.stderr


def lock_lines(extra, root=ROOT):
    """The pins of stacks/<extra>.lock: its lines that aren't a comment or blank."""
    return [x.strip() for x in (root / "stacks" / f"{extra}.lock").read_text().splitlines() if x.strip() and not x.startswith("#")]


meta = importlib.metadata.distribution("domino-agui")
METADATA = meta.read_text("METADATA")
requires = meta.requires or []
print(f"domino_agui {domino_agui.__version__} from {Path(domino_agui.__file__).resolve().parent}, the repo {ROOT}\n")

# --- PLAIN and EXTRAS: the installed package's metadata
plain = [r for r in requires if not EXTRA_MARKER.search(r)]
check("PLAIN a plain install brings no other package: no requirement outside an extra", requires and not plain, plain or "no requirements")
check("EXTRAS the metadata names the three extras", sorted(meta.metadata.get_all("Provides-Extra") or []) == ["crewai", "langgraph", "loop"],
      meta.metadata.get_all("Provides-Extra"))
code, out = script("verify")
check("EXTRAS scripts/stacks.py verify: each extra of the installed package is its lock, each requirement an exact pin with only the extra",
      code == 0, f"exit {code}: {out.strip()}")
counts = {extra: len(lock_lines(extra)) for extra in ("langgraph", "crewai", "loop")}
check("EXTRAS the first stacks: 75 pins for langgraph, 150 for crewai, 23 for loop, as the agent service's locks had besides domino-agui",
      counts == {"langgraph": 75, "crewai": 150, "loop": 23}, counts)
check("EXTRAS no lock names domino-agui: the install line gives the library's own version",
      not [x for e in counts for x in lock_lines(e) if x.startswith("domino-agui==")])

# --- VERIFY: fake wheels, each made from the installed METADATA with one change
fakes = Path(tempfile.mkdtemp(prefix="stacks-verify-"))


def fake_wheel(name, text):
    """A wheel with only a dist-info folder whose METADATA is `text`. -> its path"""
    path = fakes / name / f"domino_agui-{domino_agui.__version__}-py3-none-any.whl"
    path.parent.mkdir()
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"domino_agui-{domino_agui.__version__}.dist-info/METADATA", text)
    return path


def req_line(pin, extra):
    """The installed METADATA's Requires-Dist line of an exact pin of an extra (the check fails at once when there is none)."""
    found = re.search(rf'^Requires-Dist: {re.escape(pin)} *; *extra == "{extra}"\n', METADATA, re.M)
    if not found:
        sys.exit(f"FAIL the installed METADATA has no Requires-Dist line for {pin} in the extra {extra}")
    return found.group(0)


code, out = script("verify", "--wheel", str(fake_wheel("same", METADATA)))
check("VERIFY a wheel with the installed METADATA passes", code == 0, f"exit {code}: {out.strip()}")
line = req_line("langgraph==1.2.16", "langgraph")
cases = [
    ("a pin at another version", "other", METADATA.replace(line, line.replace("1.2.16", "1.2.17")), ["langgraph", "1.2.17", "1.2.16"]),
    ("a pin that is gone", "gone", METADATA.replace(req_line("tiktoken==0.14.0", "loop"), ""), ["tiktoken", "0.14.0", "loop"]),
    ("a package that the lock hasn't got", "added", METADATA + 'Requires-Dist: rich==14.0.0; extra == "loop"\n', ["rich", "loop"]),
    ("a requirement that isn't an exact pin (>=)", "range",
     METADATA.replace(req_line("openai==3.36.0", "loop"), 'Requires-Dist: openai>=3.36.0; extra == "loop"\n'), ["openai>=3.36.0", "loop"]),
    ("a requirement that isn't an exact pin (==3.*)", "wildcard",
     METADATA.replace(req_line("openai==3.36.0", "loop"), 'Requires-Dist: openai==3.*; extra == "loop"\n'), ["openai==3.*"]),
    ("a requirement with extras of its own", "brackets",
     METADATA.replace(req_line("anthropic==2.1.0", "loop"), 'Requires-Dist: anthropic[vertex]==2.1.0; extra == "loop"\n'),
     ["anthropic[vertex]==2.1.0"]),
    ("a marker besides the extra", "marker",
     METADATA.replace(req_line("anthropic==2.1.0", "loop"),
                      'Requires-Dist: anthropic==2.1.0; extra == "loop" and python_version < "3.14"\n'), ["anthropic==2.1.0", "python_version"]),
    ("an extra that has no lock", "unknown",
     METADATA.replace("Provides-Extra: loop\n", "Provides-Extra: loop\nProvides-Extra: autogen\n")
     + 'Requires-Dist: autogen==0.1.0; extra == "autogen"\n', ["autogen"]),
    ("a stack with no extra", "noextra",
     "".join(x for x in METADATA.splitlines(keepends=True) if 'extra == "crewai"' not in x and x != "Provides-Extra: crewai\n"), ["crewai"]),
    ("a requirement outside an extra", "plain", METADATA + "Requires-Dist: requests==2.34.2\n", ["requests==2.34.2"]),
]
for what, name, text, words in cases:
    check(f"VERIFY the fake differs ({what})", text != METADATA)
    code, out = script("verify", "--wheel", str(fake_wheel(name, text)))
    check(f"VERIFY {what}: verify fails, and names it ({', '.join(words)})", code == 1 and all(w in out for w in words),
          f"exit {code}: {out.strip()}")
shutil.rmtree(fakes, ignore_errors=True)

# --- PINS: the package's own reader of its extras
lg, cr, lp = stacks.pins("langgraph"), stacks.pins("crewai"), stacks.pins("loop")
check("PINS stacks.pins(extra) gives the installed extra's pins by normalized name, as the locks have them",
      (len(lg), len(cr), len(lp)) == (75, 150, 23) and lg["langgraph"] == "1.2.16" and lg["anthropic"] == "1.17.0"
      and cr["crewai"] == "1.15.28" and cr["anthropic"] == "0.73.0" and lp["openai"] == "3.36.0" and lp["anthropic"] == "2.1.0"
      and lg == dict(x.split("==") for x in lock_lines("langgraph")), (len(lg), len(cr), len(lp)))
try:
    stacks.pins("autogen")
    check("PINS an unknown extra is a ValueError that names the three extras", False, "no error")
except ValueError as e:
    check("PINS an unknown extra is a ValueError that names the three extras",
          all(x in str(e) for x in ("autogen", "langgraph", "crewai", "loop")), str(e))
try:
    stacks.pins("loop", ['openai>=3.36.0; extra == "loop"'])
    check("PINS a requirement that isn't an exact pin is a ValueError that names it", False, "no error")
except ValueError as e:
    check("PINS a requirement that isn't an exact pin is a ValueError that names it", "openai>=3.36.0" in str(e), str(e))
check("PINS each stack names Python versions, 3.12 or newer",
      set(stacks.PYTHONS) == {"langgraph", "crewai", "loop"}
      and all(v and all(tuple(map(int, p.split("."))) >= (3, 12) for p in v) for v in stacks.PYTHONS.values()),
      stacks.PYTHONS)

# --- CI: the workflow installs each extra on each Python version of its stack, and runs the generator
ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
matrix = set(re.findall(r'\{extra: ([a-z]+), python: "(3\.\d+)"\}', ci))
want = {(extra, python) for extra, pythons in stacks.PYTHONS.items() for python in pythons}
check("CI the stack jobs are each extra on each Python version of its stack", matrix == want,
      f"ci.yml has {sorted(matrix)}, stacks.PYTHONS gives {sorted(want)}")
check("CI each stack job runs this check with STACK_INSTALL, and a job runs it with STACK_LOCK",
      "STACK_INSTALL: ${{ matrix.extra }}" in ci and "STACK_LOCK: 1" in ci)

# --- INSTALL (slow): the wheel from the checkout, the extra into a new venv
DUMP = ("import importlib.metadata as m, json, re, sys; d = {}\n"
        "for x in m.distributions():\n"
        "    n = x.metadata['Name']\n"
        "    if n: d.setdefault(re.sub(r'[-_.]+', '-', n).lower(), x.version)\n"
        "print(json.dumps(d))")


def dump(python):
    """Each distribution that a Python sees, by its normalized name: {name: version} (the first one on sys.path, as importlib.metadata
    reads it)."""
    return json.loads(subprocess.run([str(python), "-I", "-c", DUMP], capture_output=True, text=True, check=True).stdout)


def build_wheel(directory):
    """The wheel of the checkout, built with pip from a copy (so that nothing is written in the checkout). -> its path"""
    src = directory / "src"
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "build", "dist", "*.egg-info", "__pycache__", ".venv", "venv"))
    done = subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", str(directory / "dist"), str(src)],
                          capture_output=True, text=True, env={**os.environ, "SOURCE_DATE_EPOCH": "315532800"})
    wheels = sorted((directory / "dist").glob("domino_agui-*-py3-none-any.whl"))
    if done.returncode or len(wheels) != 1:
        sys.exit(f"FAIL INSTALL no wheel was built from {ROOT}:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
    return wheels[0]


extra = os.environ.get("STACK_INSTALL")
if not extra:
    print("\nskip INSTALL: STACK_INSTALL=<extra> installs an extra into a new venv (on Linux, with the index)")
else:
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    check(f"INSTALL {extra} is a stack, and this Python ({python}) is one of its Python versions", python in stacks.PYTHONS.get(extra, ()),
          f"the stacks' Python versions: {stacks.PYTHONS}")
    work = Path(tempfile.mkdtemp(prefix="stacks-install-"))
    wheel = build_wheel(work)
    version = wheel.name.split("-")[1]
    subprocess.run([sys.executable, "-m", "venv", str(work / "venv")], check=True)
    venv_python = work / "venv" / "bin" / "python"
    base = dump(venv_python)
    pip = subprocess.run([str(venv_python), "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
                          f"{wheel}[{extra}]"], capture_output=True, text=True, timeout=1800)
    log = pip.stdout + pip.stderr
    check(f"INSTALL pip installs {wheel.name}[{extra}] into a new venv", pip.returncode == 0, log[-3000:])
    after = dump(venv_python)
    added = {d: v for d, v in after.items() if base.get(d) != v}
    want = {**dict(x.split("==") for x in lock_lines(extra)), "domino-agui": version}
    missing = sorted(f"{d}=={v}" for d, v in want.items() if d not in after)
    other = sorted(f"{d} {after[d]} (the lock has {v})" for d, v in want.items() if d in after and after[d] != v)
    extra_dists = sorted(f"{d}=={v}" for d, v in added.items() if d not in want)
    check(f"INSTALL the venv has the lock's set: {len(want) - 1} lock lines and domino-agui {version}, each at its version, and nothing "
          f"else ({len(added)} added)", not (missing or other or extra_dists),
          f"missing {missing}, at another version {other}, not in the lock {extra_dists}")
    changed = sorted(f"{d} {v} -> {after.get(d)}" for d, v in base.items() if after.get(d) != v)
    check("INSTALL pip changed no package of the new venv", not changed, changed)
    built = re.findall(r"Building wheel for (\S+)", log)
    check("INSTALL no package was built from source: each one came as a wheel", not built, built)
    pip_check = subprocess.run([str(venv_python), "-m", "pip", "check"], capture_output=True, text=True)
    check("INSTALL pip check finds no broken requirement", pip_check.returncode == 0, pip_check.stdout + pip_check.stderr)
    done = subprocess.run([str(venv_python), "-I", "-m", "domino_agui", "check", extra, "--strict"], capture_output=True, text=True,
                          cwd=work, timeout=600)
    out = done.stdout + done.stderr
    check(f"INSTALL python -m domino_agui check {extra} --strict in the venv: exit 0, each package of the stack agrees, and "
          f"{stacks.MODULES[extra]} imports", done.returncode == 0 and "Each package of the stack agrees." in out
          and f"ok       import {stacks.MODULES[extra]}" in out, f"exit {done.returncode}: {out[-3000:]}")
    shutil.rmtree(work, ignore_errors=True)

# --- LOCK (slow): the generator, in a copy of the checkout
if os.environ.get("STACK_LOCK") != "1":
    print("\nskip LOCK: STACK_LOCK=1 runs the generator (with uv and the index)")
else:
    def copy_of_repo():
        """A copy of the files that the generator reads and writes: scripts/, stacks/, pyproject.toml and domino_agui/stacks.py."""
        repo = Path(tempfile.mkdtemp(prefix="stacks-lock-"))
        shutil.copytree(ROOT / "scripts", repo / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "stacks", repo / "stacks")
        (repo / "domino_agui").mkdir()
        shutil.copy(ROOT / "domino_agui" / "stacks.py", repo / "domino_agui" / "stacks.py")
        shutil.copy(ROOT / "pyproject.toml", repo / "pyproject.toml")
        return repo

    repo = copy_of_repo()
    for f in (repo / "stacks").glob("*.lock"):
        f.unlink()
    text = (repo / "pyproject.toml").read_text()
    (repo / "pyproject.toml").write_text(re.sub(r"^\[project\.optional-dependencies\]\n.*?(?=^\[)", "", text, flags=re.M | re.S))
    code, out = script("lock", script_path=repo / "scripts" / "stacks.py")
    check("LOCK the generator writes the locks and the extras again, from a copy with no locks and no extras", code == 0,
          f"exit {code}: {out.strip()}")
    for extra in ("langgraph", "crewai", "loop"):
        made = repo / "stacks" / f"{extra}.lock"
        check(f"LOCK the generator gives the same {extra} lock again, byte for byte",
              made.is_file() and made.read_bytes() == (ROOT / "stacks" / f"{extra}.lock").read_bytes(), out.strip()[-1500:])
        pythons = ", ".join(stacks.PYTHONS[extra])
        check(f"LOCK it resolved the {extra} stack on each of its Python versions ({pythons}), with the same lock",
              f"{extra}: {counts[extra]} pins, the same on Python {pythons}" in out, out.strip()[-1500:])
    check("LOCK the generator gives the same extras in pyproject.toml again, byte for byte",
          (repo / "pyproject.toml").read_bytes() == (ROOT / "pyproject.toml").read_bytes())

    code, out = script("lock", "--check")
    check("LOCK lock --check on the checkout: the committed locks and extras are what the generator makes", code == 0,
          f"exit {code}: {out.strip()}")
    code, out = script("lock", "--check", "--extra", "loop", "--python", "3.10,3.12")
    check("LOCK a Python version where the lock is not the same is refused, and the text names it and the difference "
          "(loop on 3.10 has exceptiongroup)", code == 1 and "3.10" in out and "exceptiongroup" in out, f"exit {code}: {out.strip()}")
    code, out = script("lock", "--check", "--extra", "crewai", "--python", "3.12,3.14")
    check("LOCK a Python version where the stack does not resolve is refused, and the text names it (crewai on 3.14)",
          code == 1 and "3.14" in out and "does not resolve" in out, f"exit {code}: {out.strip()}")

    repo = copy_of_repo()
    lock = repo / "stacks" / "loop.lock"
    lock.write_text(lock.read_text().replace("openai==3.36.0", "openai==3.35.0"))
    code, out = script("lock", "--check", "--extra", "loop", script_path=repo / "scripts" / "stacks.py")
    check("LOCK lock --check fails when a committed lock differs from what the generator makes, and names the line",
          code == 1 and "stacks/loop.lock" in out and "openai==3.35.0" in out, f"exit {code}: {out.strip()}")
    repo = copy_of_repo()
    pyproject = repo / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace('"tiktoken==0.14.0",', '"tiktoken>=0.14.0",', 1))
    code, out = script("lock", "--check", "--extra", "loop", script_path=repo / "scripts" / "stacks.py")
    check("LOCK lock --check fails when the extras in pyproject.toml differ from the locks, and says so",
          code == 1 and "pyproject.toml" in out, f"exit {code}: {out.strip()}")

print("\nall checks passed" if not failed else f"\n{len(failed)} failed: {failed}")
sys.exit(1 if failed else 0)
