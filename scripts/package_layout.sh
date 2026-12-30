#!/usr/bin/env bash
# Checks the inputs that say what a package repository has, and writes the names of its packages and test projects to
# $GITHUB_OUTPUT, each list on one line with spaces between the names:
#   packages   the packages it ships: <Package> with a core, and <Package>.<adapter> for each adapter
#   package-1, package-2, ...  the same, one by one, for a step that takes one package
#   tunit      true when TUnit is one of the adapters, otherwise false
#   suites     <Package>.Tests with a core, and <Package>.<name>.Tests for each adapter and test framework
#   snapshot   <Package>.TUnit.SnapshotTests, or <Package>.SnapshotTests without a TUnit adapter
#   smoke      <Package>.<name>.SmokeTest for each adapter and test framework
# Environment:
#   PACKAGE          for example LogAssertions
#   HAS_CORE         true or false
#   ADAPTERS         the test frameworks with a package of their own, for example TUnit
#   TEST_FRAMEWORKS  the test frameworks the core is tested in without a package of its own; not set in package-publish, which
#                    runs no tests
#   GITHUB_OUTPUT
# Runs in package-ci.yml, on Linux, Windows (Git Bash) and macOS (bash 3.2), and in the package-publish action.
set -euo pipefail
set -f   # a name is split on spaces and lines, and never expanded to files
export LC_ALL=C

# package-publish has a step for the SBOM of each package.
MAX_PACKAGES=6
TESTS="${TEST_FRAMEWORKS+true}"
TEST_FRAMEWORKS="${TEST_FRAMEWORKS:-}"
FAILED=0

fail() {
  echo "::error::$1"
  FAILED=1
}

if [[ ! "$PACKAGE" =~ ^[A-Z][A-Za-z0-9]*Assertions$ ]]; then
  fail "Input 'package' must be a package name such as LogAssertions, got '$PACKAGE'"
fi
if [[ "$HAS_CORE" != true && "$HAS_CORE" != false ]]; then
  fail "Input 'has-core' must be 'true' or 'false', got '$HAS_CORE'"
fi
SEEN=" "
for NAME in $ADAPTERS $TEST_FRAMEWORKS; do
  if [[ ! "$NAME" =~ ^[A-Z][A-Za-z0-9]*(\.[A-Z][A-Za-z0-9]*)*$ ]]; then
    fail "Inputs 'adapters' and 'test-frameworks' take names such as TUnit or Xunit.Aot with spaces between them, got '$NAME'"
  elif [[ "$SEEN" == *" $NAME "* ]]; then
    fail "Inputs 'adapters' and 'test-frameworks' name $NAME more than once"
  fi
  SEEN="$SEEN$NAME "
done
if [[ "$HAS_CORE" = false && ! "$ADAPTERS" =~ [^[:space:]] ]]; then
  fail "Without a core and without adapters there is no package"
elif [[ "$TESTS" = true && ! "$ADAPTERS$TEST_FRAMEWORKS" =~ [^[:space:]] ]]; then
  fail "Inputs 'adapters' and 'test-frameworks' are both empty: the smoke test of the packages needs a test framework"
fi
if [[ "$HAS_CORE" = false && "$TEST_FRAMEWORKS" =~ [^[:space:]] ]]; then
  fail "Input 'test-frameworks' needs a core: it is what the tests in these frameworks use"
fi

IDS=""
SUITES=""
SMOKE=""
TUNIT=false
SNAPSHOT="$PACKAGE.SnapshotTests"
if [ "$HAS_CORE" = true ]; then
  IDS="$PACKAGE"
  SUITES="$PACKAGE.Tests"
fi
for NAME in $ADAPTERS; do
  IDS="$IDS $PACKAGE.$NAME"
  if [ "$NAME" = TUnit ]; then
    TUNIT=true
    SNAPSHOT="$PACKAGE.TUnit.SnapshotTests"
  fi
done
for NAME in $ADAPTERS $TEST_FRAMEWORKS; do
  SUITES="$SUITES $PACKAGE.$NAME.Tests"
  SMOKE="$SMOKE $PACKAGE.$NAME.SmokeTest"
done
COUNT=0
for ID in $IDS; do COUNT=$((COUNT + 1)); done
if [ "$COUNT" -gt "$MAX_PACKAGES" ]; then
  fail "$COUNT packages, and package-publish has the steps for $MAX_PACKAGES: add them there and raise MAX_PACKAGES"
fi
if [ "$FAILED" -ne 0 ]; then exit 1; fi

{
  echo "packages=${IDS# }"
  NUMBER=0
  for ID in $IDS; do
    NUMBER=$((NUMBER + 1))
    echo "package-$NUMBER=$ID"
  done
  echo "tunit=$TUNIT"
  echo "suites=${SUITES# }"
  echo "snapshot=$SNAPSHOT"
  echo "smoke=${SMOKE# }"
} >> "$GITHUB_OUTPUT"
echo "Packages: ${IDS# }; test projects: ${SUITES# } $SNAPSHOT$SMOKE"
