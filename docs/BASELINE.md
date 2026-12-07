# Compatibility and baseline

## v0.2.1: licence notices (Zuul 14.3.0)

Same driver code as 0.2.0; copyright notices, `NOTICE` and package metadata
added. Results for this version are in `compat.yaml`.

## v0.2.0 compatibility: Zuul 14.3.0

Verified 2026-12-07 with core tag `v14.3.0+gate` (see `compat.yaml`). The driver
code is the same as 0.1.0.

| Check | Result |
|---|---|
| Image build, driver loads as a package | Pass |
| Core loader tests | 4 of 4 pass |
| Driver unit tests | 25 of 25 pass |
| End-to-end, Docker lab | 24 of 24 pass |

Environment as for 0.1.0 (below). Upgrading Zuul from 14.2.0 changes the
database schema and cannot be undone: back up first.

## v0.1.0 compatibility: Zuul 14.2.0

Verified 2026-12-06/07 with core tag `v14.2.0+gate` (see `compat.yaml`):

| Check | Result |
|---|---|
| Image build, driver loads as a package | Pass |
| Core loader tests | 4 of 4 pass |
| Driver unit tests | 25 of 25 pass |
| End-to-end, Docker lab | 24 of 24 pass |

Environment: Docker lab on Apple silicon (amd64 emulation, sandbox off),
Forgejo 11, ZooKeeper 3.9, MariaDB 11, fresh ZooKeeper and database.

## Earlier runs on older releases

Information only; not part of the v0.1.0 compatibility statement.

| Zuul   | Unit and package checks | End-to-end (24) |
|--------|-------------------------|-----------------|
| 13.1.0 | Pass | 24 pass |
| 13.1.1 | Pass | 23 pass, 1 fail; rerun 24 pass (see below) |
| 14.0.0 | Pass | 24 pass |
| 14.1.0 | Pass | 24 pass |

## Open: one intermittent failure

- 13.1.1, first run: "approved but failing: gate fails, nothing merges". The
  approved pull request got no `zuul/gate` status within 420 seconds. Nothing
  was merged.
- Rerun of 13.1.1 on a reset lab: all 24 pass. No other release showed it.
- Cause not known: the scheduler log of the failing run was not kept. Possible
  causes include a lost or ignored review event, or slowness under emulation.
  Treat as unexplained until it is reproduced.
- A similar symptom was seen once on VMs before packaging: a failing change
  still showed `gate` pending 60 s after approval (see FINDINGS.md).

## Not covered

- Real VMs: build nodes, sandbox, cross-repository and edge-case suites
  (`lab/proxmox/`) have not been run on this packaging.
- Plain install with pip and systemd.
- High availability, load, Forgejo unavailable, fork pull requests, labels,
  tags, squash and rebase merges.

## Reproduce

```
git -C ../gateops-zuul-core fetch --tags
tools/compat.sh ../gateops-zuul-core 14.3.0
tools/e2e-matrix.sh ../gateops-zuul-core 14.3.0
```

`e2e-matrix.sh` needs a lab directory that already holds generated state
(see its header, variable `LAB`).
