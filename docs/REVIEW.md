# Code review

Check every pull request against this list. Tests show behaviour; they do not show licence compliance, secrets or whether a claim is true.

## Reused code and licences

- Is any code copied or adapted from another project? Name the source file and version in the pull request.
- Are its copyright lines kept in each derived file, and is the file marked as modified? (Apache License 2.0, section 4.)
- Is `NOTICE` updated, and still shipped in the wheel, source package and image?
- Is the source licence compatible with Apache 2.0?
- `tests/test_license_notices.py` checks the headers of the driver modules. A new module that is not derived from Zuul needs the test adjusted, not the notices copied.

## Safety

- No real host names, addresses, tokens, keys or personal data; lab values only.
- Nothing weakens a merge rule: approval, required status, merge limited to the Zuul account, merge pinned to the tested commit.

## Tests and claims

- `tools/test.sh` passes; for behaviour or packaging changes, also run the compatibility and end-to-end suites on the supported Zuul version (kept outside this repository).
- Release notes state only what was run, and list what was not.
