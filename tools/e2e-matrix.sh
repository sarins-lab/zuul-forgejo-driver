#!/usr/bin/env bash
# Run the end-to-end suites (lab/e2e.py, e2e2.py, e2e3.py) on the Docker lab for
# several Zuul releases, one after the other, and print one result line each.
# For each release: build the four images from the core release tag, reset the
# lab's ZooKeeper and database (a database cannot go back to an older Zuul),
# start Zuul, reload the configuration, run the suites. Nothing is pushed.
#
# usage: tools/e2e-matrix.sh <path-to-core-repo> <tag> [<tag> ...]
# env:   LAB   lab directory with generated state (certs, ssh, .secrets.json);
#              default ~/projects/zuul-forgejo/lab (run lab/setup.py and
#              lab/bootstrap.py once in a fresh copy to make one)
#        LOGS  directory for per-release logs; default ./e2e-logs
# Needs Docker; takes about 20 to 40 minutes per release.
set -uo pipefail
[ $# -ge 2 ] || { sed -n '2,15p' "$0"; exit 2; }
CORE=$(cd "$1" && pwd); shift
HERE=$(cd "$(dirname "$0")/.." && pwd)
LAB=${LAB:-$HOME/projects/zuul-forgejo/lab}
LOGS=${LOGS:-$PWD/e2e-logs}; mkdir -p "$LOGS"
DC="docker compose -p lab"

for T in "$@"; do
  L=$LOGS/$T; mkdir -p "$L"
  REF=v$T+gate; git -C "$CORE" rev-parse -q --verify "refs/tags/$REF" >/dev/null || REF=v$T
  WT=$(mktemp -d); rmdir "$WT"
  git -C "$CORE" worktree add -q --detach "$WT" "refs/tags/$REF" || { echo "$T: no release tag"; continue; }
  OK=1
  for C in scheduler web executor; do
    docker build --platform linux/amd64 -q -f "$HERE/docker/Dockerfile" --build-context "core=$WT" \
      --build-arg ZUUL_VERSION="$T" --build-arg COMPONENT=$C -t zuul-forgejo-$C:dev "$HERE" >>"$L/build.log" 2>&1 || OK=0
  done
  docker build --platform linux/amd64 -q -f "$HERE/docker/Dockerfile.lab-executor" -t zuul-forgejo-executor-lab:dev "$HERE" >>"$L/build.log" 2>&1 || OK=0
  git -C "$CORE" worktree remove --force "$WT"
  [ $OK = 1 ] || { echo "$T build=FAIL"; continue; }

  cd "$LAB"
  $DC stop scheduler web executor >/dev/null 2>&1
  $DC rm -sf zk mysql >/dev/null 2>&1
  docker volume rm lab_zk-data lab_zk-datalog lab_lib-mysql >/dev/null 2>&1
  $DC up -d zk mysql >/dev/null 2>&1; sleep 30
  $DC up -d --force-recreate scheduler web executor >/dev/null 2>&1; sleep 45
  docker exec lab-scheduler-1 zuul-scheduler full-reconfigure >/dev/null 2>&1
  for i in $(seq 1 30); do curl -sf localhost:9000/api/tenants | grep -q name && break; sleep 5; done
  sleep 20
  LOADED=$(docker logs lab-scheduler-1 2>&1 | grep -c "Loaded driver extension forgejo")
  for S in e2e e2e2 e2e3; do python3 "$S.py" >"$L/$S.log" 2>&1; done
  cd - >/dev/null
  P=$(cat "$L"/e2e*.log | grep -c "PASS"); F=$(cat "$L"/e2e*.log | grep -c "FAIL")
  echo "$T tag=$REF build=ok driver_loaded=$LOADED pass=$P fail=$F"
done
