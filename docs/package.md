# Read Model Replay

Compare two readers against independently reviewed snapshots, locate the first difference and export a packet that reproduces it. Use ordered pages when position matters or a bag of exact rows when duplicate counts matter. Python 3.13 and 3.14 are tested. The runtime uses only the standard library.

Try a fictional restart from an empty working directory with the package installed.

```sh
read-model-demo broken --scenario restart
read-model-demo broken --replay
read-model-replay broken --export prefix
read-model-replay prefix
read-model-demo fixed --scenario clean
read-model-review broken fixed --export proof --receipt
read-model-review broken fixed --verify-receipt proof
```

The fourth checkpoint reports 4 units instead of 6. A later refresh hides the error. Both comparisons of the captured failure should report a difference and block timing. A valid difference exits zero. Always inspect the JSON result.

Use `read-model-audit` for planned checkpoints or exact recovered bytes. Missing observations can leave the earliest difference unknown. Keep packets small and trusted. The commands load the entire history into memory. A saved report cannot establish that the original expectation was correct.

[Documentation](https://github.com/Echo-Scorpion/read-model-replay/blob/main/docs/guide.md) · [Source and examples](https://github.com/Echo-Scorpion/read-model-replay)

Copyright 2026 Echo-Scorpion. Licensed under [Apache-2.0](https://github.com/Echo-Scorpion/read-model-replay/blob/main/LICENSE). The distribution includes LICENSE and NOTICE.
