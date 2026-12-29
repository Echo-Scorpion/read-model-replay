# Contributing to Read Model Replay

Small reproductions make comparison rules easier to review. Start with the [packet contract](SPEC.md) and a [worked example](examples/01-crossed-boundary/input.json). For security concerns, follow [private reporting](SECURITY.md).

Follow the [code of conduct](https://github.com/Echo-Scorpion/read-model-replay/blob/main/CODE_OF_CONDUCT.md) in issue discussions and pull request reviews.

## Before changing a comparison

1. Reduce the problem to a fictional packet. Explain how to derive the right answer independently of the reader under test. Never attach real exports or identifiers.
2. Choose ordered pages or a bag explicitly. Record where to observe the result, including the snapshot boundary and access scope. Preserve key presence and decimal spelling.
3. Add a failing test for the earliest affected frame and a clean control. Check the reference and candidate independently. Cover a later refresh hiding the defect and recheck the saved prefix. A difference must block timing.
4. Explain any change to the input or output contract, compatibility with older packets and the upgrade path. Update the guide and expected answers when appropriate.

## Local checks

Start from the repository root using Python 3.13 or 3.14 with SQLite and zlib. The tests use the standard library.

```sh
python verify.py
python verify.py --run python app.py
python -m unittest discover -s tests -v
python -m validation.run
```

For changes to the CLI, installers or package contents, also run the [clean build and installation checks](docs/verification.md). Keep private inputs and generated files under an ignored directory such as `work/`. Inspect the complete staged diff and the file list before committing.

## Review

Describe the behavior, why the expectation is trustworthy, what the tests prove and any known gaps. A concise counterexample is more useful than a large log. Include the commands, Python version and operating system for failures. Keep unrelated formatting and dependencies out of the change.

Submit only work you have the right to contribute. Contributions are governed by [Apache-2.0](LICENSE). Preserve applicable notices and identify any added third-party source, dependency or data, its origin and its license. The repository's fixtures are fictional.
