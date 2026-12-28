# kics-scan ignore-block - Build-time CDK deployment container; pinning apk versions is impractical for ephemeral build containers
FROM public.ecr.aws/docker/library/python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
COPY --from=ghcr.io/astral-sh/uv:0.11.3@sha256:90bbb3c16635e9627f49eec6539f956d70746c409209041800a0280b93152823 /uv /uvx /bin/

COPY .cdk.staging /.cdk.staging
COPY requirements.txt /.cdk.staging/requirements.txt
WORKDIR /.cdk.staging

RUN apk add --update bash nodejs~=26 npm rsync
RUN mv -f cdk-usecase.json cdk.json
RUN npm install --location=global aws-cdk@2.1133.0
RUN uv pip install --system --requirement requirements.txt

# Run as non-root user for security
RUN addgroup -S appgroup && adduser -S appuser -G appgroup && \
    chown -R appuser:appgroup /.cdk.staging
USER appuser
