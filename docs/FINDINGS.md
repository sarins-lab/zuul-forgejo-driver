# Forgejo findings (lab)

Forgejo 11.0.16 (Gitea API 1.22), Docker, synthetic users `root`, `dev`, `reviewer`, `bot`. Scripts: `lab/setup.py`, `lab/facts.py`, `lab/f2.py`.

| Check | Result |
|---|---|
| Author approves own pull request | Refused (422) |
| Independent review | Accepted |
| Approval after a new commit | Marked dismissed and stale (with `dismiss_stale_approvals`) |
| Any writer can post a commit status under any context | Yes: forgery possible, as on GitLab |
| Merge whitelist (`bot` only) | Developer refused (405), even when approved and green |
| Merge with no review | Refused: "Does not have enough approvals" |
| Merge pinned to a different commit (`head_commit_id`) | Refused (409 "head out of date") |
| Commit pushed after the test | Refused (required status missing for the new commit) |
| Reviewed, green, tested commit, merged by `bot` | Merged (200) |

Notes
- Merge returns 405 "Please try again later" while Forgejo computes mergeability; clients must retry. Driver needs this.
- The merge whitelist replaces our GitLab server hook: only the bot account can merge, so a forged status cannot merge.

## Zuul driver results (earlier lab, before packaging; Forgejo 11.0.16, Docker)

Current per-release results: [BASELINE.md](BASELINE.md).

Driver: `src/zuul_forgejo/` (modelled on the GitLab driver; at the time of this run it sat inside the Zuul tree). Run: `lab/bootstrap.py`, then `lab/e2e.py`, `lab/e2e2.py`, `lab/e2e3.py`. Unit tests: `tests/`.

| # | End-to-end test | Result |
|---|---|---|
| 1 | `check` passes on a good pull request; status `zuul/check` and a comment | PASS |
| 2 | `check` fails on a broken pull request | PASS |
| 3 | No review: `gate` does not run, nothing merges | PASS |
| 4 | Review: `gate` runs, Zuul merges the tested commit, as the bot account | PASS |
| 5 | Approved but failing: `gate` fails, nothing merges | PASS |
| 6 | New commit after review: nothing merges; the new commit is tested again; old approval does not count | PASS |
| 7 | Review of the new commit: Zuul merges it | PASS |
| 8 | Developer forges a green status and merges: refused (405); the gate still fails the change | PASS |
| 9 | `recheck` comment starts a new check | PASS |
| 10 | `Depends-On`: dependent change waits; after the dependency is approved both merge, in order | PASS |
| 11 | Webhook without or with a wrong signature refused; right signature accepted | PASS |

Unit tests: 25 pass (approval logic, event mapping, merge retry and refusal, filters).

Bugs found by the tests and fixed in the driver
- Zuul assumes the default branch is `master` unless the driver reports it; fetched from Forgejo now.
- Conversation comments arrive as `pull_request_comment` (not `issue_comment`); they were dropped, so `recheck` did nothing.
- Reverse `Depends-On` lookup was a stub; implemented with Forgejo's pull request search, so a dependent change is queued behind its dependency.
- The reporter used `item.pipeline`; Zuul 14 needs `item.manager.pipeline`.
- A failed merge raised a second error in the reporter; it now raises `MergeFailure` as the GitHub driver does.

Behaviour to know
- Config project: tenant config needs `load-branch: main` (Zuul default is `master`); same as for GitLab.
- A restart reuses a cached layout in ZooKeeper; run `zuul-scheduler full-reconfigure` after changing the tenant file.
- Dependent changes need `merge-method: merge`: a fast-forward is refused because the dependent branch lacks the dependency. The merge is still pinned to the tested head (`head_commit_id`).

Second run: real VMs (Proxmox, Ubuntu 24.04, native x86_64, no emulation)
- Zuul, Forgejo, ZooKeeper and MariaDB in Docker on one VM; the standard executor image with the bubblewrap sandbox on (not the lab image).
- All 19 end-to-end checks above pass again (e2e, e2e2, e2e3).
- A second VM is a real build node, added through Zuul 14's built-in `static` provider (launcher, label `ubuntu-normal`, user `zuul`, key login). Config in `lab/proxmox/`.
- `lab/proxmox/e2e_node.py`: a pull request's job runs on the node (sshd on the node logs the executor's key login; the playbook asserts the host name); good change passes check and merges through the gate, broken change fails check. 4 checks pass.
- Gotchas: relative paths in a compose override resolve against the first file; macOS tar adds `._*` files that break the image build (use `COPYFILE_DISABLE=1`); a static provider needs `images:` listed in the provider.

Zuul value test (Proxmox VMs, `lab/proxmox/e2e_value.py`, 12 checks pass, 594 s)
Setup: `lab/lib` (a service) and `lab/app` (its client). One job, `cross-two-node`, runs the lib service on one node and the app client on another, with both repositories at the tested state. The two repositories share a gate queue.
| Check | Result |
|---|---|
| Harmless app change passes the two-node job | PASS |
| Control: app change that needs an unmerged lib change, no `Depends-On`: check fails | PASS |
| Additive lib change passes; the job also runs the app at `main` | PASS |
| App change with `Depends-On` the lib change: check passes while the lib change is still unmerged (tested together) | PASS |
| Approved app change waits while its dependency is unmerged | PASS |
| Lib approved: lib merges, then app, in that order, both by the Zuul account | PASS (3 checks) |
| Breaking lib change: check fails because the app's tests run on it; approved, the gate fails and nothing merges | PASS (2 checks) |
| After the merges, a fresh app change passes against the merged lib | PASS |
Notes: one assertion (job result by change number) is loose; it matches builds across both repositories. A first run failed on a bug in the test playbook (`pkill -f` killed its own shell), not on Zuul or the driver.

Edge cases (`lab/proxmox/e2e_final.py`, 13 checks pass; rerun with the value test, 25 of 25)
- Commit pushed while the gate runs: not merged, approval voided, new commit tested again. The gate status on the abandoned commit stays `pending`.
- Two approved changes editing the same line: one merges, the other is refused by the gate; main has no conflict markers.
- Four approved changes at once: four in the gate together, all merged by the Zuul account in about 30 s.
- Administrator merge (also with force merge): refused (405); the merge whitelist binds administrators. `block_admin_merge_override` is not exposed by the Forgejo 11 API, so it is not relied on.
- In the rerun, the breaking library change still showed gate `pending` 60 s after approval (first run: `failure`); it never merged either way.

Lab-only workarounds (Docker lab on Apple silicon; not driver code)
- Apple silicon: Zuul images are amd64 only, so they run under emulation; bubblewrap cannot run there. `docker/Dockerfile.lab-executor` disables the sandbox. Never use it elsewhere.
- In the Docker lab, jobs run on the executor with an empty nodeset; the VM run above uses a real node.

Not done
- Labels in the reporter, tags, fork pull requests, squash and rebase merge modes, HA of the webhook path.
- Upstream requirements: a fake Forgejo for Zuul's own test suite, driver documentation, release note.
