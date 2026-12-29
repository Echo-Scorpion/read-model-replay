# Security policy

The current `main` branch is the maintenance target. There is no separate backport commitment for earlier snapshots.

## Report privately

If the repository offers **Security → Report a vulnerability**, use [GitHub's private reporting form](https://github.com/Echo-Scorpion/read-model-replay/security/advisories/new). If the form is unavailable, use an existing private channel with the repository owner. If you have no private channel, request one in a plain issue titled “Private contact requested”. Include no technical details in that issue. Wait for a private channel before sharing the report.

Send the affected version or commit, operating system, Python version, likely impact and a minimal fictional reproduction privately. Remove account details, credentials, live records and absolute paths. Keep sensitive details out of public issues, pull requests and test logs.

## Handling packets

Use small, trusted inputs in a disposable working directory. The tools read full documents into memory. They do not sandbox decoders or authenticate the source of an expectation. Review any adapter before executing it. Receipts and prefixes can contain business data. Treat them with the same care as the original capture. Use a new export location for every run.
