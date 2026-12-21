#!/usr/bin/env bash
# Reads the target frameworks of a package's test projects from the projects themselves, so that a repository that
# adds a framework needs no workflow change, and writes them to $GITHUB_OUTPUT:
#   core, adapter, snapshot, smoke  the frameworks of each test project, separated by spaces (core is empty when
#                                   HAS_CORE is not true)
#   runtimes                        the .NET channels other than the SDK's own, one N.N.x per line, for
#                                   actions/setup-dotnet: the global.json SDK brings only its own runtime
# Environment: PACKAGE (for example LogAssertions), HAS_CORE (true or false), GITHUB_OUTPUT.
# Runs in the build job and the test jobs of package-ci.yml, on Linux, Windows (Git Bash) and macOS.
set -euo pipefail

frameworks() {
  local VALUE
  if ! VALUE=$(dotnet msbuild "$1" -getProperty:TargetFrameworks); then
    echo "::error::Could not read the target frameworks of $1: $VALUE" >&2
    return 1
  fi
  if [ -z "$(tr -d '\r' <<< "$VALUE" | xargs)" ] && ! VALUE=$(dotnet msbuild "$1" -getProperty:TargetFramework); then
    echo "::error::Could not read the target framework of $1: $VALUE" >&2
    return 1
  fi
  # On Windows the output ends in a carriage return.
  VALUE=$(tr -d '\r' <<< "$VALUE" | tr ';' ' ' | xargs)
  if [ -z "$VALUE" ]; then
    echo "::error::$1 declares no target framework" >&2
    return 1
  fi
  echo "$VALUE"
}

CORE=""
if [ "$HAS_CORE" = true ]; then
  CORE=$(frameworks "tests/${PACKAGE}.Tests/${PACKAGE}.Tests.csproj")
fi
ADAPTER=$(frameworks "tests/${PACKAGE}.TUnit.Tests/${PACKAGE}.TUnit.Tests.csproj")
SNAPSHOT=$(frameworks "tests/${PACKAGE}.TUnit.SnapshotTests/${PACKAGE}.TUnit.SnapshotTests.csproj")
SMOKE=$(frameworks "tests/${PACKAGE}.TUnit.SmokeTest/${PACKAGE}.TUnit.SmokeTest.csproj")
SDK_CHANNEL=$(dotnet --version | cut -d. -f1,2)
CHANNELS=""
for TFM in $CORE $ADAPTER $SNAPSHOT $SMOKE; do
  if [[ ! "$TFM" =~ ^net([0-9]+\.[0-9]+)$ ]]; then
    echo "::error::Unsupported target framework '$TFM' in a test project"
    exit 1
  fi
  CHANNEL="${BASH_REMATCH[1]}"
  if [ "$CHANNEL" != "$SDK_CHANNEL" ] && [[ " $CHANNELS " != *" $CHANNEL "* ]]; then
    CHANNELS="$CHANNELS $CHANNEL"
  fi
done
CHANNELS=$(xargs <<< "$CHANNELS")
{
  echo "core=$CORE"
  echo "adapter=$ADAPTER"
  echo "snapshot=$SNAPSHOT"
  echo "smoke=$SMOKE"
  echo "runtimes<<RUNTIMES"
  for CHANNEL in $CHANNELS; do echo "${CHANNEL}.x"; done
  echo "RUNTIMES"
} >> "$GITHUB_OUTPUT"
echo "SDK $(dotnet --version | tr -d '\r'); core: ${CORE:-none}; adapter: $ADAPTER; snapshot: $SNAPSHOT; smoke: $SMOKE; other runtimes: ${CHANNELS:-none}"
