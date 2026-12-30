#!/usr/bin/env bash
# Runs test projects that are built already, each on every target framework it has. A failure does not stop the others: the
# script fails at the end and names what failed.
# Usage: run_suites.sh [<argument of dotnet run>...], for example run_suites.sh -- --coverage
# Environment: PROJECTS, a line per project as target_frameworks.sh writes them: its name, which is also the name of its folder
# in tests, and its target frameworks.
# Runs in package-ci.yml, on Linux, Windows (Git Bash) and macOS (bash 3.2).
set -euo pipefail

FAILED=""
COUNT=0
# The projects on descriptor 3: a test project that reads its input would take the lines that follow.
while read -r -u 3 NAME FRAMEWORKS; do
  for TFM in $FRAMEWORKS; do
    COUNT=$((COUNT + 1))
    echo "::group::$NAME on $TFM"
    dotnet run --project "tests/$NAME/$NAME.csproj" --framework "$TFM" --configuration Release --no-build "$@" \
      3<&- || FAILED="$FAILED, $NAME on $TFM"
    echo "::endgroup::"
  done
done 3<<< "$PROJECTS"
if [ "$COUNT" -eq 0 ]; then
  echo "::error::No test project to run"
  exit 1
fi
if [ -n "$FAILED" ]; then
  echo "::error::Failed: ${FAILED#, }"
  exit 1
fi
