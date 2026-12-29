# Verification and release preparation

Use a clean checkout and run commands from its root. The supported test matrix is CPython 3.13 and 3.14 with SQLite and zlib. Keep generated output outside the tracked tree or under `work/`. Choose a fresh destination for each build.

## Check behavior

```sh
python verify.py
python verify.py --run python app.py
python -m unittest discover -s tests -v
python -m validation.run
```

The first command checks file structure only. The second copies the 12 example inputs into anonymous directories, runs the CLI, compares JSON types and values, and checks that the inputs stayed unchanged. Unit tests include interrupted SQLite commits, retries, stale display results, duplicate rows, missing observations and benchmark refusal.

The [conformance generator](../validation/heldout.py) defines the expected answers independently of the comparison code. Four groups cover allocation, display ownership, movements and precedence. Each has five families with five variations. Expect 100 correct decisions, including 20 clean cases and 80 blocked cases that each reproduce from a saved prefix. Ten histories omit earlier evidence. Those can identify an observed discrepancy while leaving its earliest point unknown.

Use `python -m validation.run --cli` to repeat the 100 comparisons and 80 prefix replays in separate processes. This takes longer than the in-process checks. The optional `python -m tools.measure` prints local diagnostic costs and verified synthetic pipeline measurements. Its diagnostic section times reproduction of a known finding. Only clean, verified workloads enter the pipeline timing section. Machine timings are environment-specific.

## Build and install

For a quick install, create and activate a virtual environment. Use `python -m venv .venv` followed by `. .venv/bin/activate` on Unix or `.\.venv\Scripts\Activate.ps1` in PowerShell. Run `python -m pip install .` for a standard source install. This may fetch build tools.

For repeatable checks start with a fresh environment with pip. Provision the hash-pinned build backend once.

```sh
python -m pip install --only-binary=:all: --require-hashes -r build-requirements.txt
```

For a machine without network access, first stage the backend wheel on a connected machine using `python -m pip download --only-binary=:all: --require-hashes -r build-requirements.txt -d work/wheels`. Copy that directory and use `--no-index --find-links work/wheels` on the install command. No third-party packages are needed at runtime.

With the backend installed, the full check runs offline.

```sh
python -B -m tools.ci --dist work/packages --installed-corpus
```

This checks the examples and unit tests, builds a source archive, builds the wheel from that archive, installs both into isolated locations and exercises all five installed console commands. It checks package metadata, compares both license files with the checkout and checks all example hashes. To test multiple local interpreters in one run, repeat `--python` with their executable paths. The first runs the installed CLI against the conformance cases.

To build again without installation, use `python -B -m tools.package work/rebuild --build-only`. Compare the two `SHA256SUMS` files. The builder fixes archive timestamps and removes machine-specific tar ownership. For matching bytes use the same revision, line endings, interpreter, backend and compression libraries. A matching checksum confirms those bytes only.

Install the verified wheel into a separate activated environment. Run the console command from the checkout root so the relative example path resolves.

```sh
python -m pip install --no-index --no-deps work/packages/read_model_replay-0.1.1-py3-none-any.whl
read-model-replay examples/03-bag-reordered
```

Expect `{"status":"equal","checked":1,"benchmark_allowed":true}`. Use `python -m pip install --no-index --no-build-isolation --no-deps .` instead for an offline source installation where the backend is already installed.

## Continuous integration

The [workflow](https://github.com/Echo-Scorpion/read-model-replay/blob/main/.github/workflows/ci.yml) uses read-only repository access. It runs the checks serially on Linux and Windows with both Python versions. In a private repository the automatic jobs are skipped. An authorized maintainer can dispatch the workflow manually after checking [included runner usage](https://docs.github.com/en/billing/concepts/product-billing/github-actions). Public pushes to `main` and pull requests run automatically. A skipped job supplies no test evidence. No step publishes a distribution.

## Prepare a release

1. Review the packet contract, changes since the previous version and compatibility notes for [older demo stores](guide.md#older-demo-stores). Make sure the version in `pyproject.toml` and the example wheel filename agree.
2. Review all tracked paths and the commit history to be shared. Use only fictional fixtures. Confirm the rights to all contributions and review dependency and notice changes. The project license and attribution are in [LICENSE](../LICENSE) and [NOTICE](../NOTICE).
3. Check the exact revision from a fresh checkout using the steps above. Confirm the example decisions, installed entry points and archive contents. Run `python -m tarfile -l work/packages/read_model_replay-0.1.1.tar.gz` and `python -m zipfile -l work/packages/read_model_replay-0.1.1-py3-none-any.whl` to inspect both lists.
4. Record the commit ID, interpreter and backend versions, checksums, test results and any skipped platforms. Rebuild after any change. Stop on a mismatch. For rollback, keep the previous verified wheel and a disposable copy of any older demo store.
5. Review the candidate with the maintainer. Visibility changes, tags, releases and registry publication are separate decisions. No automated publishing is configured.
