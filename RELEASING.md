# Releasing

A GitHub Release starts a release to PyPI. The workflow `.github/workflows/release.yml` builds the wheel and the sdist, and publishes
them with PyPI's trusted publishing after the maintainer approves. No PyPI token is kept anywhere.

Each version is a new version of each stack: the LangGraph stack 0.4.0 is `domino-agui[langgraph]==0.4.0`. The Domino agent service
runs an agent only on a stack that its list accepts, so a release goes in this order:

1. In a PR, bump `__version__` in `domino_agui/__init__.py` and add the version's entry to `CHANGELOG.md`. Versions follow semantic
   versioning. To change a stack, change its requirements in `scripts/stacks.py`, run `python scripts/stacks.py lock`, and commit the
   locks and `pyproject.toml` in the same PR.
2. Merge the PR to `main` when CI passes. CI installs each extra on each Python version of its stack, and runs
   `python -m domino_agui check <extra> --strict` there.
3. Build the library from the checkout of `main`, and run the agent service's suite on it, in the agent service's repository: each
   stack, on each Python version of the stack (`domino_agui.stacks.PYTHONS`). The suite takes a checkout of this repo, so nothing is
   published yet. Don't go on until it passes on each one.
4. Publish a GitHub Release from `main` with a new tag: `v` plus `__version__`, for example `v0.2.0`.
5. Approve the job "Publish to PyPI": it waits for the required reviewer of the GitHub environment `pypi`.
6. In a PR of the agent service, add the version to its list of accepted stacks, with the certification record of each stack. Until
   that PR is on a deployment, the deployment refuses a Job on the new version, and the refusal names the versions that it accepts.
   The agent service has its own copy of each stack's named packages and Python versions (`domino_agui.stacks.NAMED` and `PYTHONS`
   here): its check fails when they differ, and its list is the rule.

If the tag isn't `v` plus `__version__`, or isn't `vX.Y.Z`, the build job stops and says so, and nothing goes to PyPI. Delete the
release and its tag. Then publish the release again with the correct tag.

PyPI doesn't take a version two times. To fix a published release, release a new version.

The setup, one time:

- On PyPI: a trusted publisher for the project `domino-agui`, with this repo, the workflow `release.yml` and the environment `pypi`.
- On GitHub: the environment `pypi`, with the maintainer as its required reviewer.
