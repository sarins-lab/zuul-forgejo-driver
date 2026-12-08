# zuul-forgejo-driver

A [Forgejo](https://forgejo.org/) driver for [Zuul](https://zuul-ci.org/), shipped as a separate package: check and gate on pull requests.

This is not an official Zuul package. It is early software (alpha), and the name is a working name.

## Requirements

- Zuul 14.3.0 **with the driver-extension loader**: a small change that makes Zuul load drivers from the `zuul.drivers` entry-point group. Stock Zuul does not have it, so this package does nothing on an unmodified Zuul. The loader change is not part of this repository.
- Forgejo 11 (the version tested).
- Zuul 14.2.0: only 0.1.0 was tested with it, and 0.1.0 must not be redistributed (missing upstream notices). No current version supports 14.2.0.

## Install

The package is not on a package index. Install the wheel into the Python environment of every Zuul component, then restart them:

```
pip install --no-deps ./zuul_forgejo_driver-<version>-py3-none-any.whl
```

## Configure

Add a connection to `zuul.conf`:

```
[connection forgejo]
driver=forgejo
server=forgejo.example.com
baseurl=https://forgejo.example.com
cloneurl=https://forgejo.example.com
api_user=<name of the Zuul account>
api_token=<token of the Zuul account>
webhook_secret=<secret set on the Forgejo webhook>
```

Point the repository webhook in Forgejo at `https://<zuul-web>/api/connection/forgejo/payload` with the same secret.

On the protected branch, require approval and the Zuul status, and allow only the Zuul account to merge.

## What works and what was not tested

Works in our tests: check and gate on pull requests, merge of the tested commit, `recheck`, `Depends-On`, webhook signature check.

Not tested: real VMs with this packaging, a plain pip and systemd install, fork pull requests, labels, tags, squash and rebase merges.

## Development

| Path                | What                                                                            |
| ------------------- | ------------------------------------------------------------------------------- |
| `src/zuul_forgejo/` | The driver (connection, model, source, trigger, reporter)                       |
| `tests/`            | Unit tests: `tools/test.sh [zuul-version]` (needs Docker), or the dev container |
| `tools/test.sh`     | Runs the unit tests inside the official Zuul image                              |

Changes go through pull requests, reviewed against `docs/REVIEW.md`; releases are made from `main` after testing.

### Automated checks

| Workflow   | Runs on                       | What                                          | Needs                                                                                    |
| ---------- | ----------------------------- | --------------------------------------------- | ---------------------------------------------------------------------------------------- |
| CI         | pull requests, `main`         | Unit tests, package contents, Bandit, Semgrep | nothing                                                                                  |
| CodeQL     | pull requests, `main`, weekly | CodeQL security queries                       | public repository, or Code Security and variable `ENABLE_CODEQL=true`; otherwise skipped |
| Snyk       | pull requests, `main`, weekly | Snyk Code; `main` shown in Snyk UI            | secret `SNYK_TOKEN`; otherwise nothing is scanned and a warning is shown                 |
| End-to-end | by hand, version tags, weekly | The external end-to-end suites                | settings listed in `.github/workflows/e2e.yml`; otherwise skipped                        |

A skipped or warning-only check is not a pass.

Semgrep and Snyk Code findings are also uploaded to GitHub Code scanning, under the same condition as CodeQL. Pull requests from forks are not uploaded.

Snyk runs in the organisation `sarins-lab`. A fork or copy sets the repository variable `SNYK_ORG` to its own; the token must have access to it.

## Licence

Apache License 2.0. Derived from Zuul's GitLab driver; see `NOTICE`.
