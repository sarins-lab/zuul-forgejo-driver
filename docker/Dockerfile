# Official Zuul image + our core change + the Forgejo driver package.
# COMPONENT is one of: scheduler, executor, web, launcher, merger
#
# Build (BuildKit) with the core repository as a named context:
#   docker build --platform linux/amd64 -f docker/Dockerfile \
#     --build-context core=../gateops-zuul-core \
#     --build-arg COMPONENT=scheduler -t zuul-forgejo-scheduler:dev .
ARG ZUUL_VERSION=14.3.0
ARG COMPONENT=scheduler
FROM --platform=linux/amd64 quay.io/zuul-ci/zuul-${COMPONENT}:${ZUUL_VERSION}
# Core change: Python sources of the core repository over the installed zuul.
# The core snapshot has no built dashboard, so the image's web assets stay.
COPY --from=core /zuul /tmp/zuul-core
RUN cp -r /tmp/zuul-core/. "$(python3 -c 'import zuul,os;print(os.path.dirname(zuul.__file__))')/" \
 && rm -rf /tmp/zuul-core
# The driver, as an ordinary package (loaded through the entry point).
COPY pyproject.toml README.md LICENSE NOTICE /tmp/driver/
COPY src /tmp/driver/src
RUN pip install --no-cache-dir --no-deps /tmp/driver && rm -rf /tmp/driver
