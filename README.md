# Read Model Replay

[![Verify on main](https://github.com/Echo-Scorpion/read-model-replay/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Echo-Scorpion/read-model-replay/actions/workflows/ci.yml) · [Apache-2.0](LICENSE)

A refresh can hide a bad page. Two readers can even return the same wrong balance. Read Model Replay checks each reader against an independent expectation at every recorded event, reports the first difference and saves the shortest chronological prefix that reproduces it.

Use the Python library or CLI to check paginated queries, migrations, cached displays and decoded messages. The runtime uses the Python standard library, including SQLite and zlib. The examples are fictional.

## Try a page boundary

From the repository root with Python 3.13 or 3.14, run the following commands. No installation is needed. Use a new export directory each time.

```sh
python -m read_model_replay examples/01-crossed-boundary --export work/first
python -m read_model_replay work/first
```

Both commands print the same decision.

```json
{"status":"difference","checked":2,"benchmark_allowed":false,"event":"index","side":"candidate","field":"part","expected":"A-1","actual":"A.1","page":1,"row":2}
```

At event 2, the last row of page 1 contains `A.1` instead of `A-1`. The two parts traded places across the page boundary. Both have quantity zero, so totals agree. Event 3 restores the correct order. The [original history](examples/01-crossed-boundary/input.json) has three events and the saved packet needs only two.

**Check the JSON decision.** A valid comparison exits zero for both agreement and a difference. A difference always sets `benchmark_allowed` to `false`. Structural or runtime errors exit nonzero. Existing export directories are refused.

### When order can change

A `bag` comparison ignores page boundaries and ordering but still counts duplicate rows. Run these two cases with the same policy.

```sh
python -m read_model_replay examples/03-bag-reordered
python -m read_model_replay examples/04-extra-duplicate
```

| Case | What changed | Decision | `benchmark_allowed` |
| --- | --- | --- | --- |
| [03 · Reordered](examples/03-bag-reordered/input.json) | Four rows move from two pages to one. | [Equal](expected/03-bag-reordered.json) | `true` |
| [04 · Extra duplicate](examples/04-extra-duplicate/input.json) | The reader returns three copies of `A-1` at quantity `0` instead of two. | [Difference in multiplicity](expected/04-extra-duplicate.json) | `false` |

Use `ordered` when the position itself matters, as in the first example.

## Install from a checkout

In a fresh virtual environment, run `python -m pip install .` from the repository root. Pip may download build tools. For an offline install or a verified wheel, follow the [build guide](docs/verification.md). The package has no third-party runtime dependencies. Run the installed command from a directory containing the packet you want to check.

```sh
read-model-replay examples/07-restart-drops-update
```

Or use the same packet from Python in the checkout.

```python
from read_model_replay import compare, failing_prefix, read_packet

packet = read_packet("examples/07-restart-drops-update")
finding = compare(packet)
assert finding.status == "difference"
assert finding.as_dict()["expected"] == "6"
assert finding.as_dict()["actual"] == "4"
assert compare(failing_prefix(packet, finding)) == finding
```

The reader restarted with the new revision but the old quantity. An opening balance of 4 plus a receipt of 2 requires 6.

## Choose what must match

| Question | Use |
| --- | --- |
| Did a reader change page boundaries, row order or exact text? | `ordered` preserves every page, including empty ones. |
| Does row order vary while duplicates matter? | `bag` compares counts of exact rows across pages. |
| Can a checkpoint be missing, or must bytes survive a round trip? | `read-model-audit` checks observations against a separate plan. |
| Did a correction fix the whole history? | `read-model-review` checks a saved prefix and the correction against unchanged expectations. |
| Can the JSON and zlib path be timed? | `read-model-benchmark` checks its own workload and withholds timings if any repetition differs. |

Follow the [recovery walkthrough](docs/guide.md#recovery-and-display) to reproduce a delayed reply overwriting a balance of 6 with 4. Replay the corrected reader against the same expectations, including the final refresh that hides the defect. The [packet contract](SPEC.md) defines field precedence, missing versus null quantities and coordinates. Browse [12 sample packets](examples/) and their [expected decisions](expected/).

## Limits

- Supply a separately reviewed expectation. Copying one implementation's output can hide a shared bug.
- The first observed difference identifies where the evidence diverges. An earlier cause may be outside the recording. The prefix preserves the chronology through the finding.
- A packet holds one policy and a fixed row shape. Map every significant field without loss before comparing. Keep captures small, trusted and local. The tools load them into memory.
- A match covers the observations supplied. It grants no general performance or rollout approval.

## Check the checkout

```sh
python verify.py --run python app.py
python -m unittest discover -s tests -v
python -m validation.run
```

See [verification and release preparation](docs/verification.md), [contributing](CONTRIBUTING.md) and [private security reporting](SECURITY.md).

## License

Copyright 2026 Echo-Scorpion. Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE).
