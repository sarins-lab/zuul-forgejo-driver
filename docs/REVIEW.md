# Code review

Check every pull request against this list. Tests show behaviour; they do not
show licence compliance, secrets or whether a claim is true.

## Reused code and licences

- Is any code copied or adapted from another project? Name the source file and
  version in the pull request.
- Are its copyright lines kept in each derived file, and is the file marked as
  modified? (Apache License 2.0, section 4.)
- Is `NOTICE` updated, and still shipped in the wheel, source package and image?
- Is the source licence compatible with Apache 2.0?
- `tests/test_license_notices.py` checks the headers of the driver modules. A
  new module that is not derived from Zuul needs the test adjusted, not the
  notices copied.

## Safety

- No real host names, addresses, tokens, keys or personal data; lab values only.
- Nothing weakens a merge rule: approval, required status, merge limited to the
  Zuul account, merge pinned to the tested commit.

## Tests and claims

- `tools/test.sh` passes; for behaviour or packaging changes, run
  `tools/compat.sh` and `tools/e2e-matrix.sh` on the supported Zuul version.
- Release notes, `compat.yaml` and `docs/BASELINE.md` state only what was run,
  and list what was not.

## Findings

| Date | Finding | Cause | Fix |
|---|---|---|---|
| 2026-12-07 | `src/zuul_forgejo/` is derived from Zuul's GitLab driver but lacked its copyright lines and a "modified" note. In releases 0.1.0 and 0.2.0 | Files adapted without carrying the notices over; reviews and tests did not check for them | 0.2.1: notices restored, `NOTICE` added. Do not redistribute 0.1.0 or 0.2.0 |
