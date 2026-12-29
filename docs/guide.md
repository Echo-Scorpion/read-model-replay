# Capture, compare and replay

Use this guide when a reader, projection or display has changed and the new result looks plausible. Start by deciding which observations the consumer is allowed to see. A complete answer for an unobserved stage is unknowable from a later snapshot.

## Pick the expectation before running the readers

| Workflow | Independent expectation | Comparison |
| --- | --- | --- |
| Ordered inventory and search | Authorized selection, fixed cut, page width and deterministic tie-breaker | Ordered pages, including empty pages |
| Migration of allocations | Reviewed source ledger plus explicit transformation rules | Bag of rows with duplicate counts |
| Materialized view refresh | Reconstruction from base records at the same cut | Bag unless selection or order is contractual |
| Cache return or reconnect | Opening balance plus accepted movements, including current request ownership | Ordered checkpoints before and after reconnect |
| Cross-version client | Reviewed older and newer examples with presence and exact text | Business values after decoding, plus byte identity where recovery promises it |
| Job coverage | Individual allocations from the agreed scheduling rule | Compare each job even when totals agree |

For example, opening stock of 4 and a committed receipt of 2 require 6. If both implementations display 4 after restart, comparing them with each other will pass. If the event ledger is missing, a separately verified close can establish the wrong balance. It cannot locate an earlier lost event. Never derive expectations by saving the candidate's output.

## Original packet

The [v1 contract](../SPEC.md) fixes order, field precedence and coordinates. Callers map their data to one selection, integer revision and pages of rows. A part is a string. Quantity may be absent, null or a string, including an empty one. A numeric quantity would erase lexical details such as trailing zeros. Leave opaque revision tokens in the selection identity and map the independently reviewed cut to an integer without numeric coercion.

```python
from read_model_replay import compare, failing_prefix

def view(rows):
    return {"scope": "allocation-7", "revision": 2, "pages": [rows]}

truth = view([{"part": "007"}, {"part": "007"}, {"part": "007", "qty": None}])
before = view([{"part": "007", "qty": None}, {"part": "007"}, {"part": "007"}])
after = view([{"part": "007"}, {"part": "007", "qty": None}, {"part": "007", "qty": None}])
packet = {"policy": "bag", "frames": [
    {"event": "reopen", "truth": truth, "reference": before, "candidate": after}
]}
result = compare(packet)
assert result.as_dict()["expected"] == {"item": {"part": "007"}, "count": 2}
assert result.as_dict()["actual"]["count"] == 1
assert compare(failing_prefix(packet, result)) == result
```

The first changed key is the absent quantity. It precedes null in the bag policy. The reference's different order is valid. An ordinary set would contain the same two keys before and after and miss the loss.

- `compare(packet)` validates the complete shape, then examines events chronologically. Within an event it checks reference against truth before candidate against truth. Use `.as_dict()` for JSON. A malformed tail is a structural error.
- `failing_prefix(packet, result=None)` returns a separate chronological packet ending at the first difference. It refuses equality and a supplied decision that no longer matches. No earlier prefix can contain that difference. The library never sorts ordered pages or guesses a causal minimum.
- `read_packet(directory)` reads `input.json` with strict UTF-8 JSON handling. Duplicate keys, unknown columns, invalid quantity types and non-finite constants fail validation.
- `export_prefix(source, destination)` writes a new directory outside the input and checks the saved decision. A normal comparison has no file output. Use a new name after a failed or interrupted export. Check any existing directory manually before reuse.

The input profile is intentionally closed. For a new kind of row, use a lossless, versioned mapping with a known counterexample. Define its identity, grouping and ordering before reducing it to a part and quantity. If a field affects behavior and cannot be retained, extend the profile and verifier together. Do not drop columns just to pass validation.

## Coverage and recovered bytes

The optional audit format separates the independent plan from the observations. Freeze the plan before observing a caller. Use stable checkpoint IDs. Assign selection, access epoch, sort contract and snapshot boundary explicitly. Treat the plan and observation labels as a local pairing convention. Keep the pair together.

```python
from copy import deepcopy
from read_model_replay.audit import audit

def count(revision, qty):
    return {"scope": "bin-2", "revision": revision,
            "pages": [[{"part": "0001", "qty": qty}]]}

plan = {
    "format": "plan/1", "case": "receipt-9", "policy": "ordered", "history": "complete",
    "checks": [
        {"id": "a", "stage": "delta", "event": "receipt", "truth": count(8, "6")},
        {"id": "b", "stage": "display", "event": "reopen", "truth": count(8, "6")}
    ]
}
observations = {
    "format": "observations/1", "case": "receipt-9",
    "checks": [{"id": "b", "reference": count(8, "6"), "candidate": count(8, "4")}]
}
finding = audit(plan, observations)
assert finding["missing"] == ["a"]
assert finding["first_observed"]["actual"] == "4"
assert finding["earliest_divergence"] is None
repaired = deepcopy(observations)
repaired["checks"][0]["candidate"] = count(8, "6")
assert audit(plan, repaired)["status"] == "incomplete"
```

Put the two objects in `plan.json` and `observations.json`. Use `history: "snapshot_only"` when earlier observations were never available. A missing checkpoint or expected byte stream blocks timing. A difference with complete evidence up to that point can still be localized even if a later checkpoint is missing. A missing earlier checkpoint leaves the earliest divergence unknown. Unknown IDs, repeated IDs, ordering changes and case mismatches are structural errors.

For example, suppose all earlier observations agree and a decoded row drops a required null. Even if the recovered bytes for that same checkpoint are missing, the row proves the first difference occurred there. The audit reports the checkpoint in `earliest_divergence`, includes its ID in `missing_wire` and blocks timing. If the bytes were missing at an earlier checkpoint, only `first_observed` is known.

To require lossless recovery, add `wire_hex` to a planned check with the exact submitted bytes encoded in hexadecimal. Include the recovered bytes on the matching observation. The comparison reports the first differing zero-based byte offset, with null for the shorter side at its end. A business difference takes precedence within the same checkpoint. A correct byte round trip cannot repair bad input rows.

```powershell
python -m read_model_replay.demo work/gap --scenario gap
python -m read_model_replay.audit work/gap --export work/gap-proof
python -m read_model_replay.audit work/gap-proof
python -m read_model_replay.demo work/transport --scenario wire
python -m read_model_replay.audit work/transport
```

The gap case expects 9 after two more receipts but observes 6. The wire case adds one trailing space to a valid JSON message. All decoded rows still agree. Neither case produces a standalone v1 packet because it could lose a decisive part of the evidence.

## Recovery and display

```powershell
python -m read_model_replay.demo work/late --scenario late --seed 0
python -m read_model_replay.demo work/late --replay
python -m read_model_replay.demo work/restored --scenario journey --seed 0
python -m read_model_replay.review work/late work/restored --export work/late-prefix --receipt
```

The search narrows to part 0001, then restores all three pages. Another connection still sees 4 during staging. The first interruption rolls back. The retry commits 6 and loses its reply. A duplicate delivery after reopening cannot add the receipt a second time. The decoded state and current display agree at 6. A delayed response then overwrites only the displayed rows with the original 4 in the faulty run. The final refresh heals it. The expected first finding is checkpoint 11, page 1, row 1, candidate quantity.

Use a separate `StockStore` connection to observe staging or commit between pages. A nested transaction on the same connection is rejected and leaves the outer operation intact. Calling `restart()` during staging rolls back the receipt and returns `interrupted` from `apply()`. Request identities are checked before replacing the active display. A revision must be an integer, so a Boolean or floating-point value cannot take ownership of revision 1.

| Scenario | Derivation or expected first observation |
| --- | --- |
| `clean` | Opening plus accepted receipts. Duplicate delivery contributes zero. A gap requires a fresh authorized selection. |
| `boundary` | A-1 and A.1 swap across the cut at opening. Both report zero. |
| `restart` | Current revision with the old quantity after restart. |
| `shared` | Both readers show the old quantity. Reference fails first. |
| `gap` | Missing resync and a supported closing mismatch. |
| `codec` | Recovered bytes match, decoder drops the null on Z. |
| `wire` | Equal meaning, extra byte at recovery. |
| `stale` | Old cached selection survives the first commit on a new source. |
| `jobs` | Job allocations 3 and 7 appear as 7 and 3. Total remains 10. |
| `journey`, `late` | Identical search and recovery. Only the latter accepts the obsolete display. |

A recipe records the versioned scenario and seed. Replay recreates storage and reruns the known sequence, then compares the generated documents with the saved evidence. It never runs commands from an input file. A prefix answers a different question by rechecking only the captured data. The seeded examples use one unique row per part and positive integer receipts. The comparator itself accepts duplicates and exact textual quantities.

### Older demo stores

The fictional stock reader treats a forward gap as a request for an authorized replacement. Suppose the stored view is at 7 and a receipt for 9 → 10 arrives first. `apply()` returns `resync` and keeps the view at 7, including after a restart. Subsequent deltas cannot fill the gap. Supply a complete same-scope snapshot at 10 or later via `resync()`. If another receipt advances the known target to 11, the replacement must cover 11. An older or failed replacement leaves the prior view and recovery requirement intact. The calling adapter is responsible for checking authorization and completeness.

The 0.1.1 reader opens 0.1.0 demo stores. Reading an older store or retrying a recorded receipt preserves the old format. The first forward gap upgrades the file in the same transaction that records the required revision. New stores already use this format. The 0.1.0 reader refuses the new format because it cannot enforce that requirement. Use a disposable copy if you need to compare versions. To reproduce an older run, replay its original JSON recipe in fresh storage. Never reuse a demo database as an application database.

## Corrections and timing

Use `read-model-review FAILURE CORRECTION --export NEW_DIRECTORY --receipt` to save the prefix and `review.json`. Recheck the saved files with `read-model-review FAILURE CORRECTION --verify-receipt NEW_DIRECTORY`. The policy, chronology and every expected snapshot must stay unchanged. The whole correction must be equal. The original failure remains blocked. The report compares canonical JSON fingerprints and recomputes decisions. It does not authenticate a source or replace independent review.

Use `read-model-benchmark DIRECTORY --check decoded --samples 21` only with a complete JSON/zlib workload. It rejects a changed input, a wire mismatch, evidence gaps or a failing repeat. No sample is released on failure. The measured stages include preparing a view from JSON, encoding, compression, decompression, decoding, first-display reconstruction and independent verification. Total excludes verification. A negotiated cross-version envelope or other codec needs its own verified timer. Timing one input grants no permission for another.

The Python benchmark takes a private copy of the selected check, comparison policy and reference before calling a decoder. A temporary change to the caller's policy or expected rows cannot authorize a wrong sample. Each repetition must match the original expectation. The final evidence check also rejects changes to the overall capture.

The comparison, demo and audit commands exit zero for valid decisions. The separate benchmark exits 1 when blocked. Errors in the input, the requested export or the correction exit 2. Keep inputs and exports local. The library loads whole packets into memory and is intended for bounded test evidence.
