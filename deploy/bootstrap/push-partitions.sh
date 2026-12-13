#!/usr/bin/env sh
# Entry point for the chart's post-install/post-upgrade bootstrap Job.
#
# Pushes the Core SRE observability partition, the observe-only partitions for
# the Helm-owned substrate (guardian, monofs), and the chart-rendered partitions
# Guardian owns at runtime (doctor, lb, agent, kestrel, ...).
set -eu

if [ "${STRATA_CORE_SRE:-true}" = "true" ]; then
  /usr/local/bin/push-core-sre.sh /partitions/core-sre
fi

if [ -n "${STRATA_PLATFORM_PARTITIONS:-}" ]; then
  /usr/local/bin/push-platform-partitions.sh
fi

if [ -n "${STRATA_GENERATED_PARTITIONS:-}" ]; then
  /usr/local/bin/push-generated-partitions.sh
fi
