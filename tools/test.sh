#!/usr/bin/env bash
# Run the driver unit tests inside a Zuul image, against the source in this
# checkout (Zuul is not installable as a plain library on the host).
#
# usage: tools/test.sh [zuul-version] [unittest arguments...]
#   tools/test.sh                      all tests on 14.2.0
#   tools/test.sh 14.2.0 -v            verbose, on 14.2.0
# Needs Docker. The first run pulls the official image.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
V=14.2.0
if [[ ${1:-} =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then V=$1; shift; fi
exec docker run --rm --platform linux/amd64 -v "$HERE:/src:ro" -w /src \
    -e PYTHONPATH=/src/src -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint python3 "quay.io/zuul-ci/zuul-scheduler:$V" \
    -m unittest discover -s tests "$@"
