#!/usr/bin/env bash
# Reads the target frameworks of a package's test projects from the projects themselves, so that a repository that
# adds a framework needs no workflow change, and writes them to $GITHUB_OUTPUT:
#   suites, snapshot, smoke  a line per project: its name and its frameworks, with spaces between them. run_suites.sh
#                            takes such lines
#   runtimes                 the .NET channels other than the SDK's own, one N.N.x per line, for
#                            actions/setup-dotnet: the global.json SDK brings only its own runtime
# Environment: SUITES, SNAPSHOT and SMOKE, the names of the projects as package_layout.sh writes them; GITHUB_OUTPUT.
# Runs in the build job and the test jobs of package-ci.yml, on Linux, Windows (Git Bash) and macOS.
set -euo pipefail
set -f   # a name is never expanded to files

# The names in a text, with one space between them: a property separates them with semicolons, and on Windows the output of
# MSBuild ends in a carriage return. No tr or xargs, as Git Bash starts a program slowly.
names() {
  local IFS=$' \t\r\n;'
  # shellcheck disable=SC2086  # split into words on purpose
  set -- $1
  IFS=' '
  echo "$*"
}

frameworks() {
  local VALUE
  if ! VALUE=$(dotnet msbuild "$1" -getProperty:TargetFrameworks); then
    echo "::error::Could not read the target frameworks of $1: $VALUE" >&2
    return 1
  fi
  if [ -z "$(names "$VALUE")" ] && ! VALUE=$(dotnet msbuild "$1" -getProperty:TargetFramework); then
    echo "::error::Could not read the target framework of $1: $VALUE" >&2
    return 1
  fi
  VALUE=$(names "$VALUE")
  if [ -z "$VALUE" ]; then
    echo "::error::$1 declares no target framework" >&2
    return 1
  fi
  echo "$VALUE"
}

# Writes an output with a line per project, and adds the frameworks of the projects to ALL.
ALL=""
write_frameworks() {
  local NAME="$1" PROJECT VALUE TEXT=""
  for PROJECT in $2; do
    VALUE=$(frameworks "tests/$PROJECT/$PROJECT.csproj")
    TEXT="$TEXT$PROJECT $VALUE"$'\n'
    ALL="$ALL $VALUE"
  done
  printf '%s<<PROJECTS\n%sPROJECTS\n' "$NAME" "$TEXT" >> "$GITHUB_OUTPUT"
  printf '%s' "$TEXT"
}

write_frameworks suites "$SUITES"
write_frameworks snapshot "$SNAPSHOT"
write_frameworks smoke "$SMOKE"
SDK=$(dotnet --version)   # on a line of its own, so that a failure stops the script
SDK=$(names "$SDK")
SDK_CHANNEL=${SDK%"${SDK#*.*.}"}
SDK_CHANNEL=${SDK_CHANNEL%.}
CHANNELS=""
for TFM in $ALL; do
  if [[ ! "$TFM" =~ ^net([0-9]+\.[0-9]+)$ ]]; then
    echo "::error::Unsupported target framework '$TFM' in a test project"
    exit 1
  fi
  CHANNEL="${BASH_REMATCH[1]}"
  if [ "$CHANNEL" != "$SDK_CHANNEL" ] && [[ " $CHANNELS " != *" $CHANNEL "* ]]; then
    CHANNELS="$CHANNELS $CHANNEL"
  fi
done
CHANNELS=${CHANNELS# }
{
  echo "runtimes<<RUNTIMES"
  for CHANNEL in $CHANNELS; do echo "${CHANNEL}.x"; done
  echo "RUNTIMES"
} >> "$GITHUB_OUTPUT"
echo "SDK $SDK; other runtimes: ${CHANNELS:-none}"
