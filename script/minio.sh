#!/usr/bin/env bash
# Runs the local S3-compatible store for redacted conversation logs.
#   brew install minio, then: script/minio.sh
set -euo pipefail
mkdir -p var/minio
MINIO_ROOT_USER=provider-desk MINIO_ROOT_PASSWORD=provider-desk-local \
  exec minio server var/minio --address 127.0.0.1:9000 --console-address 127.0.0.1:9001
