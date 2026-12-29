# Read-model comparison and replay

A change to paging, a database projection or a codec should preserve the business view. The first disagreement can vanish on the next refresh. Keep it visible, and keep the input needed to reproduce it.

## Evidence

Each `input.json` has `policy` and a nonempty chronological `frames` list. Each frame names an `event` and supplies three snapshots, `truth`, `reference` and `candidate`. The first is a reviewed expectation. The others model the current and proposed implementations. Snapshots contain `scope`, integer `revision` and `pages`. Each page is an array of rows with a text `part` and optional `qty`. Quantity is a string or JSON null. Preserve punctuation, leading zeroes, decimal formatting and key presence.

Process events in input order. At each event compare reference against truth, then candidate against truth. The same wrong answer from both implementations must still fail. For each comparison, first compare scope, then revision, then content. Stop on the first mismatch.

## Comparison policies

**Ordered.** Compare page count, then visit each page in order. Compare its row count before visiting rows in order. Compare `part` then `qty` within each row. Never reorder or flatten the pages. Use fields `page_count`, `row_count`, `part` or `qty`. A missing quantity is represented in the difference by `{"absent":true}`. A present null stays null.

**Bag.** Page boundaries and position have no meaning. Preserve duplicate multiplicities. Compare exact rows by part in Unicode code-point order, then quantity category in the order absent, null, text, then by the exact text if present. Select the first differing key across the union. Use field `multiplicity`, with each side represented by `{item, count}`. A side can have count zero. Keep the original row with its key presence in `item`.

## Result and replay

- Agreement returns only `status = equal`, `checked` equal to the frame count and `benchmark_allowed = true`.
- A difference returns `status = difference`, `benchmark_allowed = false` and `checked` equal to the one-based index of that event. Include `event`, `side` (`reference` or `candidate`), `field`, `expected` from truth, `actual` from the selected side, `page` and `row`. Both coordinates start at one. Use null where a coordinate is inapplicable. A row-count mismatch identifies the page only. Scope, revision, page count and bag comparisons have no coordinates.

Provide a separate pure operation returning `{policy, frames}` through the first failed frame. Replaying it must reproduce the same finding. Allow an explicit output destination for this evidence outside the input folder. Normal verification should emit only the decision object.

## Worked example

[The first case](examples/01-crossed-boundary/input.json) swaps A-1 and A.1 across pages while their quantities stay zero. The second frame differs at page 1, row 2. The third frame would hide the defect. In the shared-error example the reference fails before the candidate is compared.

Use ordinary JSON for the first two adapters. A later serializer or compressor adapter should reconstruct an equivalent business view. Record timing separately from verification. An equal result covers only the tested frames and gives no speed guarantee.

## CLI and acceptance checks

The command `python app.py` takes one directory argument, which may be an absolute path containing spaces. Read only that packet’s input files. The directory name is arbitrary. Preserve its contents and send exactly one UTF-8 JSON object to stdout. Send ordinary diagnostics to stderr. Return zero for every specified outcome, including review findings, failures within a simulated system and modeled invalid inputs. Use a nonzero status with a clear message for structural or runtime errors outside the profile.

From the library root, `python verify.py --run python app.py` runs the implementation on fresh copies of all 12 inputs. The checker compares key presence, JSON types, values and array order. Object key order and whitespace do not matter. Each example has a 30-second timeout. `python verify.py` by itself checks readability only. See the [verification guide](docs/verification.md) for the full suite.

Appending a matching frame after a divergence must leave the first finding unchanged. Replaying only the prefix through that divergence must reproduce the reported event, side, position and field.

The optional `--export NEW_DIRECTORY` flag writes and rechecks that prefix. See the [guide](docs/guide.md) for the separate coverage, recovery, review and timing commands. Their reports do not change the v1 decision object.
