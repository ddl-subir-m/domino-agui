# Changelog

The changes in each release of domino-agui. The versions follow [semantic versioning](https://semver.org).

## 0.4.0

A stack in one pip line: one extra for each framework.

Added:

- Three extras, `langgraph`, `crewai` and `loop`: `pip install "domino-agui[langgraph]==0.4.0"` installs the library with each package
  of the framework's stack, each at one exact version. The pins are the packages of the Domino agent service's framework images of
  0.3.0, with the library at 0.4.0. LangGraph and the loop are on Python 3.12, 3.13 and 3.14, and CrewAI on 3.12 and 3.13
  (`ag-ui-crewai` allows no Python 3.14). A plain `pip install domino-agui` still brings no other package.
- `domino_agui.stacks`: `PYTHONS`, the Python versions of each stack, and `pins(extra)`, the extra's exact pins in the installed
  package's metadata. A ValueError names an unknown extra, and a requirement that isn't an exact pin with only the extra as marker.
  `NAMED`, the named packages of each stack (the packages that the agent server's `GET /health` reports), and `MODULES`, the module of
  each stack's framework.
- The check command, `python -m domino_agui check <extra> [--strict]`: what a Job of the Domino agent service finds for the packages
  of the Python that runs it. It compares the Python and each package of the stack with the installed ones, imports the framework's
  module, and prints each difference with both versions and what a Job does: a named package refuses the Job, another package is a
  warning. Exit code 1 for a difference that a Job refuses, or a module that doesn't import, else 0. With `--strict`, each difference
  gives 1. It can't know which stacks a deployment accepts.
- The stacks' generator, `scripts/stacks.py`, and its locks in `stacks/`, one for each extra. It resolves each stack with uv for
  x86_64 Linux on each Python version of the stack, stops when a Python version gives another lock, and writes the extras from the
  locks. `scripts/stacks.py verify` fails when a package's extras differ from the locks.
- Python 3.14 for the core.
- The CI installs each extra on each Python version of its stack, runs the check command there with `--strict`, and runs the
  generator again.

Changed:

- The README's install section: how to install a stack, and what a plain install gives. On Domino, the Environment of a framework
  agent needs a stack: before, the README said that you don't install anything there.
- A framework module that can't import its framework gives the stack's pip line in its ImportError, not the name of an Environment.
- `AGENT_FRAMEWORK`: the README and the docstrings say that an Environment built with a stack's pip line doesn't set it. Only a
  framework image that the agent service made before the stacks sets it.
- The release steps: the agent service's suite runs on each stack, on each of its Python versions, before the release is published,
  and the agent service adds the version to its list after.

## 0.3.0

Helpers for an agent's own graph and for gateway calls from code, and a higher output limit.

Added:

- The task's facts as data: `contract.task(context)` gives the facts of the run's context as a dict, or None when the run has no
  facts. `contract.FACTS` is the context item's description, and `contract.FACTS_VERSION` is the version that `task()` reads.
- Gateway calls from your own code: `contract.gateway_call(name, args)` gives the relay's `ToolResult`, and `contract.call_json(name,
  args)` gives the answer as JSON. Outside a Job, `gateway_call()` raises `RelayError`, and the message names `AGENT_SERVICE_URL`.
  On a denial or a failed call, `call_json()` raises `ToolError`. `ToolResult.json()` gives the JSON at the start of a tool's answer.
- Helpers for your own LangGraph graph (`domino_agui.langgraph`): `finish(text)` makes a text the run's last message, so the task's
  result. `quiet(runnable)` keeps the inner model calls out of the AG-UI stream. `structured(model, schema, parse=None)` gives a typed
  answer with no forced tool choice, and asks the model one more time when an answer does not fit. It raises `Unusable`, or
  `Refused` when the model refuses. `chat_model()` takes `max_tokens=`.
- `contract.MAX_TOKENS`, the output limit of each model call: 16,000, or the value of `AGENT_MAX_TOKENS` in the Job.
  `contract.EMPTY_ANSWER` and `contract.AT_LIMIT` are the texts that the ready-made agents use.

Changed:

- The ready-made agents set the output limit `contract.MAX_TOKENS` on each model call, unless the agent's own model sets one. Before,
  a model alias with no profile got 4,096 output tokens, and the loop used 4,096.
- After an empty answer (no text and no tool call), the ready-made LangGraph agent and the loop ask the model one more time, one time
  in each AG-UI run. A second empty answer ends the run with no result.
- In the ready-made LangGraph agent and the loop, when the last answer stops at the output limit, the task's result is
  `contract.AT_LIMIT`, a blank line, then the cut text.
- `contract.system_prompt()` leaves the task's facts out of the system prompt. Code reads them with `task()`.

## 0.2.0

The first release on PyPI. Its API is the API of the library in the Domino agent service's certified Environments.

- The core, on the standard library only: the agent server on a Unix socket (`serve()`, `start_server()`), one AG-UI run with its
  lifecycle rules (`Run`, `Resume`, `LifecycleError`), the converters for the OpenAI chat format and the Anthropic Messages format
  (`domino_agui.convert`), and the relay client (`Relay`, `ToolResult`, `RelayError`).
- The agent contract's shared parts (`domino_agui.contract`): `ask_human` and its texts, the system prompt from the run's context, the
  model alias and its format, the relay's tools, and the own tools' schema, call and name check.
- A ready-made agent for each framework, with the helpers that it is made from: `domino_agui.langgraph` (`build_graph`),
  `domino_agui.crewai` (`build_flow`) and `domino_agui.loop` (`handler`, for the Anthropic and OpenAI SDKs). Each module's `agent()`
  takes two options, `model=` and `tools=`.
- Python 3.10, 3.11, 3.12 and 3.13.
