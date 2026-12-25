# How to contribute

We welcome patches, tests and reproducible defect reports.

## SDK 4.x test contributions

Start with the [test engineering guide](docs/hardware/test-contributing.md) for the first local run, CL1 backlog, working examples and review criteria. Target `4.0-dev` for SDK 4.x changes. Search existing issues by case ID before claiming a task.

- Use the [test task template](.github/ISSUE_TEMPLATE/test-case.md) to agree on scope, thresholds and ownership.
- Use the [defect report](.github/ISSUE_TEMPLATE/test-defect.md) to preserve the first failure and link subsequent runs.
- Include the [test PR checklist](.github/PULL_REQUEST_TEMPLATE/test.md) with your results. If GitHub does not offer these templates on the default branch, copy the body from `4.0-dev`.

Separate software results from physical measurements. Redact private paths, keys, device identifiers and user data. Keep raw traces in controlled storage. A review or task assignment does not authorize hardware operations.

## Developer Certificate of Origin

Contributions must include a [Developer Certificate of Origin](https://developercertificate.org) sign-off. You or your employer retain copyright to your contribution. When you agree to the DCO, use `git commit -s` to add your `Signed-off-by` line.

## Code reviews

All submissions, including those by project members, require review through [GitHub pull requests](https://docs.github.com/en/pull-requests).

## Community guidelines

This project follows the [Contributor Covenant Code of Conduct](CODE_OF_CONDUCT.md).
