# zuul-forgejo-driver

Forgejo driver for [Zuul](https://zuul-ci.org/) (Apache License 2.0), shipped as
a separate package. Zuul finds it through the `zuul.drivers` entry point, so no
Zuul file is patched.

Working name: rename before publishing. Not an official Zuul package.

## Status

Version 0.2.0. Baseline results: [docs/BASELINE.md](docs/BASELINE.md).
Forgejo behaviour: [docs/FINDINGS.md](docs/FINDINGS.md). Requires a Zuul that loads driver
extensions (core change in the companion repository `gateops-zuul-core`),
compatible with Zuul 14.3.0 (v0.2.0; for Zuul 14.2.0 use 0.1.0).

| Path | What |
|---|---|
| `src/zuul_forgejo/` | The driver (connection, model, source, trigger, reporter) |
| `tests/` | Unit tests: run with `tools/test.sh [zuul-version]` (needs Docker) |
| `lab/` | Docker lab and end-to-end scripts (Docker and Proxmox VMs) |
| `docker/` | Image: official Zuul + core change + this package |
| `docs/FINDINGS.md` | Verified Forgejo behaviour and test results |

## Use

Not released yet and not on a package index. Install from a checkout into the
Zuul environment, then configure a connection and restart:

```
pip install --no-deps /path/to/this/checkout
```

```
[connection forgejo]
driver=forgejo
...
```

## Working rules

- No direct merge to `main`; work on branches, merge by pull request.
- Releases are made from `main` after validation.
