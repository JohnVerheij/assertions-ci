# assertions-ci

Shared GitHub Actions building blocks for the [DotNetAssertions](https://dotnetassertions.dev) package family,
so a CI or release fix lands once instead of once per package repository: a reusable CI workflow that is also the
build stage of a release, and a composite action for the publish stage.

> **Scope:** internal tooling for the `*Assertions` repositories. It is public so those public repositories
> can call it. It is not a general-purpose product and makes no stability promise outside the family.

## Contents

| Path | Purpose |
| --- | --- |
| `.github/workflows/package-ci.yml` | Reusable CI for one package repository: build, tests with coverage on each target framework (Linux x64), the same tests on Windows x64 and optionally on macOS ARM64 and Linux ARM64, license gate, .NET release gate, pack, API compatibility suppression check, dependency minimum gate, NuGet package validation, XML documentation check, package-content check, smoke test against the packed package, README code samples, Native AOT gate. With `release: true`, the build stage of a release, with the TUnit contract tests |
| `.github/actions/package-publish/` | Composite action for the publish job of a package repository's `release.yml`: tag and checksum checks, attestations, NuGet push, GitHub release |
| `.github/workflows/package-lint.yml` | Reusable family lint: CHANGELOG format, package versions, the inputs of the CI and release builds, PackageTags, known British spellings, README facts, target frameworks, the shared files against the family templates, and typos with the family dictionary |
| `.github/workflows/package-docs.yml` | Reusable documentation site: build, internal link check, docfx, GitHub Pages deployment |
| `.github/workflows/package-codeql.yml` | Reusable CodeQL analysis (the C# of the shipped projects under `src/`, and the repository's workflows), with the shared configuration in `codeql/package-config.yml` |
| `.github/workflows/package-zizmor.yml` | Reusable zizmor audit of the repository's workflows |
| `renovate/family.json` | Shared Renovate preset of the package repositories |
| `templates/package/` | The family templates: the files every package repository shares, with placeholders |
| `typos/family.toml` | The family dictionary for typos: excluded generated files and the words that are correct in the family |
| `scripts/family_lint.py`, `scripts/family_sync.py`, `scripts/docs_linkcheck.py`, `scripts/render_templates.py` | The family lint, the template check and sync, the docs link check, and the template rendering for the workflow linters, with unit tests |
| `scripts/xmldoc_check.py`, `scripts/nuget_validation.py`, `scripts/package_files.py`, `scripts/coverage_table.py`, `scripts/readme_samples.py` | The package checks of `package-ci.yml` (see [Package checks](#package-checks)), with unit tests |
| `scripts/package_layout.sh`, `scripts/target_frameworks.sh`, `scripts/run_suites.sh` | The names of the packages and test projects of a repository, their target frameworks, and the runs of the test projects, for `package-ci.yml` on every system (the first one also for `package-publish`), with unit tests |
| `scripts/http_retry.py` | Reads a URL and tries again when the server is busy or the connection breaks, for `dependency_minimums.py`, `verify_tag.py` and `published_version.py`; `nuget_validation.py` uses its list of HTTP statuses that can be over in a moment; with unit tests |
| `scripts/csharp_text.py`, `scripts/csharp_conditions.py`, `scripts/csharp_names.py` | Tell code, literals and comments apart in the C# of a README sample, work out its `#if` lines, and find the names that it declares and uses, for `readme_samples.py`, with unit tests |
| `scripts/markdown_fences.py` | Finds the fenced code blocks of a Markdown file as CommonMark does, and what each line is (code, HTML or paragraph text), for `readme_samples.py`, `docs_linkcheck.py` and `dependency_minimums.py`, with unit tests |
| `.github/workflows/dependency-graph.yml` | Reusable workflow that submits the resolved NuGet dependencies (exact versions, transitive included) to GitHub's dependency graph |
| `scripts/license_gate.py` | License gate used by `package-ci.yml`, with unit tests in `scripts/test_license_gate.py` |
| `scripts/net_line_gate.py` | .NET release gate used by `package-ci.yml`: no runtime, ASP.NET Core or extensions package that ships to consumers comes from a newer .NET release than its target framework, with unit tests |
| `scripts/dependency_snapshot.py` | Builds the dependency snapshot from the restore output, with unit tests |
| `scripts/release_version.py`, `scripts/release_notes.py`, `scripts/verify_tag.py`, `scripts/published_version.py` | Version gate, CHANGELOG extraction, tag check and comparison with nuget.org for releases, with unit tests |
| `scripts/dependency_minimums.py` | Dependency minimum gate used by `package-ci.yml` (see [Package checks](#package-checks)), with unit tests |
| `.github/workflows/actionlint.yml` | Lints every workflow (syntax, expressions, shellcheck), including the workflow templates rendered for a demo package |
| `.github/workflows/zizmor.yml` | Security audit of the workflows, including the rendered workflow templates (blocks on findings) |
| `.github/workflows/codeql.yml` | CodeQL analysis of the workflows (`actions` language) |
| `.github/workflows/scripts.yml` | Runs the script unit tests with coverage and fails below 90% line and branch coverage (coverage.py, hash-pinned in `scripts/requirements-ci.txt`) |
| `.github/workflows/tunit-contract.yml`, `tests/TUnitContract/` | Builds and runs the TUnit contract tests on `net10.0` and `net11.0`, on the referenced TUnit version and on `TUnitContractMinimum`, for every pull request, every push to `main` and manual runs; one test file per upstream TUnit fix the family depends on (see [The TUnit contract tests](#the-tunit-contract-tests)) |
| `.github/workflows/renovate-config.yml` | Validates the family preset, the repository template that extends it and this repository's Renovate configuration with Renovate's own validator (`--strict`; the preset and the template as repository configuration, `--no-global`) |
| `.github/workflows/spelling.yml` | typos with the family dictionary on this repository, so a dictionary change is proven here first |
| `.github/workflows/scorecard.yml` | OpenSSF Scorecard supply-chain analysis |
| `.github/workflows/dependency-review.yml` | Blocks pull requests that introduce a vulnerable dependency |
| `.github/workflows/release.yml` | Creates this repository's GitHub release from the CHANGELOG when a `vX.Y.Z` tag is pushed |

## Using `package-ci.yml`

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  ci:
    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@<commit-sha> # vX.Y.Z
    with:
      package: LogAssertions
    permissions:
      contents: read
      id-token: write   # Codecov upload through OIDC
```

### Inputs

| Input | Default | Meaning |
| --- | --- | --- |
| `package` | (required) | Package name without the `.TUnit` suffix, for example `LogAssertions` |
| `has-core` | `true` | `false` when the repository ships no framework-agnostic core, only the package of an adapter |
| `adapters` | `TUnit` | The test frameworks with a package of their own, with spaces between them, for example `MSTest NUnit` (see [More test frameworks](#more-test-frameworks)) |
| `test-frameworks` | empty | Other test frameworks in which the core package is tested; needs `has-core` (see [More test frameworks](#more-test-frameworks)) |
| `line-threshold` | `0.90` | Minimum merged line coverage |
| `branch-threshold` | `0.90` | Minimum merged branch coverage |
| `expected-package-files` | empty | Newline-separated paths that must be in one of the packed packages, for example `build/SnapshotAssertions.TUnit.targets`, or an analyzer such as `analyzers/dotnet/cs/TracingAssertions.Analyzers.dll` (see [Package checks](#package-checks)) |
| `license-allowlist` | empty | Newline-separated `PackageId=license` entries accepted besides MIT, for example `Grpc.Core.Api=Apache-2.0`; use `PackageId=file` for a package that ships a license file |
| `readme-samples` | `report` | What a README C# sample that does not compile does: `report` (a warning on its README line) or `enforce` (fails the build); see [README code samples](#readme-code-samples) |
| `test-macos-arm64` | `false` | `true` adds `Test (macOS ARM64)`, for a package with code for macOS, or whose results can differ there (see [Jobs](#jobs)) |
| `test-linux-arm64` | `false` | `true` adds `Test (Linux ARM64)`, for a package whose results can differ on an ARM processor (see [Jobs](#jobs)) |
| `release` | `false` | Release build; see [Releasing](#releasing-package-ciyml--package-publish) |

`ci.yml` and `release.yml` pass the same inputs, except `release`, so that a release passes the gates and the systems of
CI. The [family lint](#the-support-workflows) compares them. It reads a call written as in the example above: keys without
quotes, each input on a line of its own (a value of more lines as a `|` block), no quote or `#` in any other value, and one
call per file. It reports a call in another YAML form, as a difference could then go unseen, and an expression
(`${{ ... }}`) as a value: that can be another one in a release, also when both files have the same expression. Only the
`uses:` line of the call and comment lines may name `package-ci.yml`, and when one of the two files has a call, the other one
must have one too. The lint also compares `package`, `has-core`, `adapters` and `test-frameworks` with the projects in `src/`
and `tests/`, as a project that they leave out would ship and run nowhere, and the `package`, `has-core` and `adapters` of
`package-publish`, which fails a release with other packages than those.

### Repository contract

The workflow finds everything by convention:

| Path | Role |
| --- | --- |
| `global.json` | SDK version |
| `src/<Package>/` | Framework-agnostic core (when `has-core`) |
| `src/<Package>.TUnit/` | TUnit adapter |
| `tests/<Package>.Tests/` | Core tests, run with coverage (when `has-core`) |
| `tests/<Package>.TUnit.Tests/` | Adapter tests, run with coverage |
| `tests/<Package>.TUnit.SnapshotTests/` | Public API snapshot tests |
| `tests/<Package>.TUnit.SmokeTest/` | External consumer of the packed adapter; assembly name `Smoke.Consumer` |
| `.config/codecoverage.settings.xml` | Coverage scope |
| `packages.lock.json` | Lock file per project; the restore runs with `--locked-mode` (the smoke test project has none, because it consumes the package packed in the same run) |
| `.config/dotnet-tools.json` | Must include `dotnet-reportgenerator-globaltool` (the coverage merge: with more than one test project, or with one that targets more than one framework, there is more than one report), `cyclonedx` (the release SBOM) and `docfx` (the documentation site); `family_sync.py` checks all three |
| `src/*/CompatibilitySuppressions.xml` | ApiCompat suppressions, committed; pack regenerates them, and a changed or new file fails the build |
| `tests/ReadmeSamples.Prelude.cs` | Optional: what the README samples use without declaring it (see [README code samples](#readme-code-samples)) |

### More test frameworks

A repository can have more adapters than the one for TUnit, and other ones. `adapters` names them all, by the part of the
package name after `<Package>.`. For `adapters: MSTest Xunit.Aot` the workflow expects, and packs, tests and releases:

| Path | For each name in |
| --- | --- |
| `src/<Package>.<name>/` | `adapters` |
| `tests/<Package>.<name>.Tests/`, run with coverage | `adapters` and `test-frameworks` |
| `tests/<Package>.<name>.SmokeTest/`, assembly name `Smoke.Consumer` | `adapters` and `test-frameworks` |
| `tests/<Package>.SnapshotTests/`, public API snapshot tests, run without coverage | one, instead of `tests/<Package>.TUnit.SnapshotTests/`, when `TUnit` is not in `adapters` |

`test-frameworks` is for a core package that works in a test framework as it is: its tests and its smoke test run in that
framework, and there is no package for it. The smoke test of a repository is always in a test framework, so one of the two
inputs has a name. Every package of a repository has the same version. The TUnit contract tests of a
release run only for a repository with a TUnit adapter.

Every test project is a program that `dotnet run` starts, on Microsoft.Testing.Platform, and takes the coverage options of
`Microsoft.Testing.Extensions.CodeCoverage`; a smoke test project needs no coverage. The [Native AOT gate](#jobs) publishes
every smoke test project. One whose test framework cannot run natively turns that off with
`<SmokeNativeAot>false</SmokeNativeAot>`, which the run shows as a notice, and at least one must run natively.
`scripts/package_layout.sh` gives every job the names of the packages and the projects.

`package-publish` takes the same `adapters`. It has a step for the SBOM of each package, for six packages at most.

### Jobs

A job that builds or tests has its system and processor in its name; a caller's job `ci` shows it as `ci / <job>`:

| Job | Runs | What it does |
| --- | --- | --- |
| `Build, test & pack (Linux x64)` | always | Every gate below: the suites with coverage, pack, the smoke test, the Native AOT gate; with `release: true` also the release files |
| `Test (Windows x64)` | always | Build, and every suite on every target framework, with coverage outside a release, except for the snapshot suite (for Codecov only): paths, line endings, links, file modes and owners differ from Linux |
| `Test (macOS ARM64)` | with `test-macos-arm64: true` | The same as on Windows |
| `Test (Linux ARM64)` | with `test-linux-arm64: true` | The same as on Windows, without coverage: it runs the code that the Linux x64 job runs |
| `TUnit contract (Linux x64)` | release builds | The [TUnit contract tests](#the-tunit-contract-tests) on the TUnit minimum of the packed TUnit adapter |
| `Upload coverage` | other builds | The coverage reports of Linux x64, Windows and macOS to Codecov in one upload, with the only OIDC token; also when a test job failed or never got a runner, with the reports there are |

The coverage thresholds apply to the merged report of the Linux x64 job only. Windows and macOS collect coverage too, for
Codecov, which merges the reports of one commit: a line that only one system runs (code for that system) counts as
covered. A line with branches that each system covers only in part (such as `OperatingSystem.IsWindows() ? a : b`) can
still show as partial. A test that needs one system skips itself on the others.

Linux x64 and Windows x64 always run, so they have no input: every ruleset of the family requires both. Any other system
is off until the package turns it on, with the input that is named after its job:

- **macOS ARM64** for a package with code for macOS, or whose results can differ there. macOS runners are scarce, and a
  release waits for the job. Without it, a problem that only macOS has shows at the consumer.
- **Linux ARM64** for a package that computes with floating-point numbers, whose results can differ from the ones on x64.
  It tests ARM without waiting for a Mac. It does not replace macOS, whose math functions, such as `Math.Sin`, are other
  ones than those of Linux.

A package that tests on Linux ARM64 also requires `ci / Test (Linux ARM64)` in its ruleset: Renovate merges on the
required checks alone. `ci / Test (macOS ARM64)` stays optional there, as a pull request can wait hours for a runner; a
release always waits for it.

GitHub has more runners (macOS on Intel, Windows on ARM). One that a package needs gets its input the same way:
`test-<system>-<processor>`, default `false`, and `Test (<System> <processor>)` as its job.

### Target frameworks

Each test project's frameworks come from the project itself (`TargetFrameworks`, or `TargetFramework`), read with
`dotnet msbuild -getProperty` (`scripts/target_frameworks.sh`). The suites (`scripts/run_suites.sh`), the smoke tests
and the Native AOT gate run once per framework, and the coverage reports of all runs are merged before the thresholds
apply. On Windows, and on the other systems of the package, the suites run once per framework too (see [Jobs](#jobs)).
The SDK comes from `global.json`, so it must support the newest framework the projects target (the .NET 11 SDK for
`net11.0`; the .NET 10 SDK fails with `NETSDK1045`). For every other .NET version the projects target, the workflow
installs that version's SDK for its runtime, and `global.json` keeps selecting the pinned one. So once `global.json`
selects the .NET 11 SDK, a repository adds `net11.0` next to `net10.0` by changing its projects only. A test project
must target `netX.Y` frameworks only.

Every project of a repository lists the target frameworks of the TUnit adapter (of the core in a repository without
one), except a Roslyn component: a source generator or analyzer that ships inside a package, which targets
`netstandard2.0`, the target the C# compiler loads it from. A project is one when its last unconditioned declaration of
the property, in an unconditioned property group directly under the project, is
`<IsRoslynComponent>true</IsRoslynComponent>`. The `.NET` badge of every README names exactly those .NET versions, and so
does each of its requirements lines that names one: a line with the `**Requirements:**` label, a line that starts with a
plain `Requirements:`, or a line with the minimum of a test framework, such as `NUnit 5.1.0 or later`. The root README and
the one of every adapter must have the badge and at least one such line. `family_lint.py` checks
this, so a framework added to the projects but not to a README fails the lint. Per framework, the .NET release gate
below checks that no shipped runtime, ASP.NET Core or extensions package comes from a newer .NET release.

When `global.json` moves to the .NET 11 SDK, pack writes `CompatibilitySuppressions.xml` without a byte order mark.
The suppression check below compares the file byte for byte (apart from line endings), so commit the file as pack
writes it.

Pack runs package validation against the previous release (`PackageValidationBaselineVersion`). The workflow
packs with `-p:ApiCompatGenerateSuppressionFile=true`, so pack rewrites `CompatibilitySuppressions.xml` instead of
failing, whatever the project sets. The build fails when that changes a committed file or adds one (including one
that a `.gitignore` pattern would hide), so every public API difference from the baseline shows up in the pull
request: run `dotnet pack -p:ApiCompatGenerateSuppressionFile=true` locally and commit the regenerated file. Line
endings don't count.

The comparison leaves out the attributes listed in `.config/apicompat-excluded-attributes.txt` (a family template,
passed to package validation by the `Directory.Build.targets` template): TUnit's `GenerateAssertionAttribute`, whose
expectation message changes with a failure text, and the compiler's state machine attributes, whose argument names a
generated class that is renumbered whenever a method is added. Neither changes what a consumer compiles against, so
the suppression file records only real API differences.

A smoke test project references its package, for example, as
`<PackageReference Include="<Package>.TUnit" Version="$(SmokePackageVersion)" />` with a `*-*` default for
`SmokePackageVersion`, so CI tests exactly the version it just packed.

The build job can only read the repository. The coverage reports go to Codecov from a separate job, the only
one with an OIDC token, so build and test code never runs next to a credential. Codecov uses OIDC, so the
repository needs no `CODECOV_TOKEN` secret.

### Package checks

Besides the tests, `package-ci.yml` checks what a consumer gets:

| Check | What fails |
| --- | --- |
| Coverage per test run | Nothing: before the merge, a table in the job summary shows each suite's coverage per framework and assembly, so code that only one framework covers shows. The thresholds apply to the merged report |
| NuGet package validation | [Meziantou's validator](https://github.com/meziantou/Meziantou.Framework) on every packed package: SourceLink and a deterministic build, symbols whose sources resolve, XML documentation, readme, license, repository metadata, tags, optimized assemblies. An icon is required from version 1.0.0. When all it reports is addresses that gave no answer for a moment (HTTP 408, 429 or 5xx on a source file, a broken connection, or a project page that cannot be read), it runs again after 15, 30 and 60 seconds, but no new run starts more than five minutes after the first one, and it fails when that did not help. For a project page the tool does not say what the answer was, so a wrong address runs again too, and the error then says to check it. The tool's version is pinned in the workflow and updated by Renovate here |
| Dependency minimums | `scripts/dependency_minimums.py` compares the dependency minimums of each packed package with those of its baseline: the highest version on nuget.org that is not above the packed one (the version before it, or the version itself once it is published; a release is never compared with a preview), in each target framework the baseline also has. A raised minimum reaches every consumer, so an entry of the version's CHANGELOG section (a paragraph, also one wrapped over several lines, such as a list item; a heading; or a table row) must name the dependency in code formatting and give its new minimum, not as the old one after "from", as in ``- **`TUnit.Assertions`** and **`TUnit.Core`** minimum versions raised from 1.85.0 to 1.90.2.`` For a package version that is not on nuget.org yet, a missing entry fails a release build and any build whose CHANGELOG has a heading for the version, also an empty one (a release pull request). On other builds it is a notice. A package version that is already on nuget.org, after its release or as one package of a partly published release, is compared with itself as published, so a dependency update since then is a notice. A notice gives the entry the next release needs, so the update still merges, and that entry under `[Unreleased]` answers it. A failure to read nuget.org, after four tries, fails a release build only; an unreadable CHANGELOG or package (also a packed version or dependency minimum that is not a version), or packed packages that differ in version, fail every build. A dependency on another package of the same build, as an adapter has on its core package, is not checked |
| XML documentation | `scripts/xmldoc_check.py` on the packed XML documentation, which is what an IDE shows: an empty member, a generator placeholder summary (`Generated extension method for ...`), or an `<inheritdoc cref>` (also one inside `<summary>`) that leads to no summary. A summary with only a reference such as `<see cref>` counts. A target is resolved in the same framework where it exists; a member of a documented type without an entry of its own is reported, any other target outside the packages (TUnit, the .NET libraries) is not checked |
| Package contents | `scripts/package_files.py` when `expected-package-files` is given: a path that is in none of the packed packages. An analyzer can be in the core package: a project that references only the adapter gets it too. NuGet imports `build/<package>.props` and `build/<package>.targets` (also from `buildTransitive/` and `buildMultiTargeting/`) only from the package of that name, so for a file named after one of the packages only that package counts |
| .NET release gate | `scripts/net_line_gate.py` on the restore output of `src/*`: per target framework, a package that ships to consumers (the license gate's walk) and ships one version per .NET release must not be newer than the framework. Microsoft.Extensions.Logging 11.0.0 in the `net10.0` dependencies fails it. Such a package is a `System.*`, `Microsoft.Extensions.*`, `Microsoft.AspNetCore.*`, `Microsoft.Bcl.*`, `Microsoft.NETCore.*` or `Microsoft.Win32.*` package whose `.nuspec` repository is `dotnet/dotnet`, `dotnet/runtime`, `dotnet/aspnetcore` or `dotnet/extensions`; a package whose `.nuspec` names no repository is not checked. Build-only packages (PrivateAssets=all, such as SourceLink) are not checked either |
| README code samples | See below; `report` by default |

#### README code samples

`scripts/readme_samples.py` turns every C# sample of the root README and the package READMEs (`src/*/README.md`) into a
project, `tests/.readme-samples/<name>/` (generated, not committed), for each smoke test project
(`tests/<Package>.<name>.SmokeTest/`), and the step builds it against the packed packages. The project takes the smoke
test project's SDK, `OutputType`, `EnableNUnitRunner` and package references, with the packed version, and turns
implicit usings and nullable reference types on, as in a consumer's project. The smoke test project names its SDK in the
`Sdk` attribute or in an `<Sdk>` element; an import of an SDK (`<Import Sdk="...">`) is an error, and so is a
`PackageReference` with `Update` or `Remove`. A reference keeps a condition on the target framework, so a dependency can
have a version per framework, and one on `PublishAot`, so a package that only the native publish of the smoke test needs
does not count. Any other condition is dropped. A nullable warning in a sample is an error, because it breaks the build
of a consumer that treats warnings as errors. `#line` directives map every sample line back to its README, so an error
names the README line. With `readme-samples: enforce` the build fails. With `report` it is a warning: the first ten
errors as annotations on their README lines (GitHub shows ten per step) and all of them in the job summary. A code block
that no fence closes fails the step in both modes.
The compiler reports errors inside method bodies only once every declaration compiles, so fixing samples comes in
waves: build again after each round until the list is empty.

To build the samples locally, pack with a new version that no release has, from the repository root, and give the
script that version and the name and target frameworks of every smoke test project, one per line:

```sh
(
  set -e
  VERSION=99.0.0-local.$(date +%Y%m%d%H%M%S)
  dotnet pack -c Release -o artifacts -p:Version=$VERSION
  PROJECTS="<Package>.TUnit.SmokeTest net10.0 net11.0
            <Package>.NUnit.SmokeTest net10.0 net11.0"
  python3 <assertions-ci>/scripts/readme_samples.py <Package> $VERSION "$PROJECTS"
  FAILED=0
  for PROJECT in tests/.readme-samples/*/ReadmeSamples.csproj; do
    { dotnet restore "$PROJECT" --force-evaluate &&
      dotnet build "$PROJECT" --configuration Release --no-restore; } || FAILED=1
  done
  exit $FAILED
)
```

The example has a smoke test for TUnit and one for NUnit. Without the NUnit line the script would not know that name, and a
sample for NUnit only would compile for TUnit. The loop builds every project, also after a failure, and the exit code is 1
when one of them failed.

The restore takes the packed packages from `artifacts` through the smoke test's NuGet.config. Each pack gets its own
version because NuGet keeps a package in the global packages folder by name and version: a second pack under the same
version would be restored from there, the build of the earlier pack. Never restore a local pack under a released
version: the build stays in the global packages folder under that version, and every other repository on the machine
then restores it instead of the package on nuget.org. Its lock file records the local build's hash, and its CI fails
with NU1403.

The conventions:
- A fenced block whose info string starts with `csharp`, `cs` or `c#` is a sample. ` ```csharp no-compile ` opts a
  block out: pseudo code, a deliberately wrong example, a sample of another package. A block inside a block quote
  (`> `) is no sample: a quote is an aside, such as an example of a mistake.
- A sample compiles in the project of every test framework. One for a single test framework names it, as in
  ` ```csharp NUnit `, and compiles in that project only; ` ```csharp MSTest NUnit ` compiles in both. The name is the one
  in the name of the smoke test project (`Xunit.Aot` is another one than `Xunit`), in any case. A word that names no smoke
  test project of the repository counts as no name. GitHub and nuget.org show such a block like any other C# block.
- Every fenced block of a README must close (CommonMark). A closing fence has nothing but the fence characters on its
  line and is indented at most three spaces, counted from the content of its list item or block quote. A line
  such as "\`\`\` More text." does not close a block: GitHub and nuget.org then render the rest of the README as code,
  or the rest of the list item or block quote when that ends the block. The step fails on any block that no fence
  closes and names its README line, in both modes.
- A sample may mix what a consumer writes in different places. Its leading `using` and preprocessor directives go to the
  top of the file, each top-level type declaration with its attributes into the sample's own namespace, each member
  declaration (one that starts with an attribute, an access modifier or `readonly`) into a class, and every other line,
  in order, into an async method of that class. A line inside an open string, comment or bracket, or after an unfinished
  statement or declaration (one whose last line does not end in `;` or `}`), stays with the line before it. So does a
  line that no statement or declaration starts with, such as one with `=`, `.` or `with` in front. A sample with a
  file-scoped namespace compiles as a file of its own, its namespace prefixed with the sample's, so two samples may
  declare the same types. A constructor on its own cannot compile: show it in its type, or mark the sample with
  `no-compile`.
- A sample is checked as the code of a consumer: the analyzers of the packages run on it with their default settings. An
  `.editorconfig`, a `.globalconfig` and the `NoWarn` of the repository do not count. So a TUnit assertion without
  `await` is an error. The use of something obsolete is one too, unless its `[Obsolete]` has a diagnostic ID of its own.
- A `using` directive or an assembly attribute can name a type or a namespace that the sample or the prelude declares:
  in the generated file it has the full name. A sample with a namespace under one of a package, as in
  `namespace MyPackage.Samples;`, needs a `using MyPackage;` above the namespace, and cannot write `MyPackage.SomeType`:
  that is a name in its own `MyPackage`. In its own code, a sample cannot put `global::` in front of a name of its own.
- An `#if` can stand anywhere in a sample. Each target framework gets the lines that compile there, with the symbols
  that the .NET SDK defines in a Release build and those that the sample defines itself. A symbol that the project turns
  out to have otherwise is an error on the README line that uses it.
- An assembly attribute, such as `[assembly: Parallelize]`, stands in front of the namespace. The samples of a test
  framework are one assembly, so the same text as in an earlier sample is left out: every README can show a complete
  file. A missing `using` for it then shows in the first of those samples only. Comments and spaces do not count, but
  the same text with a name that is another `using` alias is another attribute. A type in it that one sample declares
  has to be in each sample with that attribute. An attribute that the assembly can have once needs the same values in
  every sample.
- A `global using` holds for all samples of a test framework, as they are one assembly, unless it names something that
  its own sample declares. Another sample can repeat it, and a `using` alias can have the same name and another target,
  unless an assembly attribute in its sample uses it. A `using` of a namespace that only another sample declares is no
  error either, but its types are not there.
- `tests/ReadmeSamples.Prelude.cs` declares what the samples use without declaring it: global usings, types in
  namespace `ReadmeSamples`, and fields or helpers of `public partial class Prelude` there, from which every wrapping
  class derives. A field `protected FakeLogCollector collector = new();` serves every sample that uses `collector`.
  `tests/ReadmeSamples.Prelude.<name>.cs` does the same for the samples in one test framework.
- The samples see the packages the smoke test project references. A sample that needs another package (for example
  `Microsoft.Extensions.TimeProvider.Testing` for `FakeTimeProvider`) needs that reference in the smoke test project,
  or the `no-compile` mark when the package would only serve the sample.

## The support workflows

Four reusable workflows replace the copies each package repository used to keep. The repository keeps a thin caller
with its own triggers and permissions; the scripts and configuration come from the workflow's own commit, so they
always match the pinned version. `family_sync.py --write` writes the callers (see
[Family templates](#family-templates)).

| Workflow | Caller needs | What it runs |
| --- | --- | --- |
| `package-lint.yml` | `contents: read` | `scripts/family_lint.py`: the CHANGELOG format (with an `[unreleased]` link that compares from the newest version), the same `<Version>`, once, in all projects under `src/`, in the form `1.2.0` or `1.2.0-preview.1` and not behind the CHANGELOG, the same inputs for `package-ci.yml` in `ci.yml` and `release.yml` (except `release`), with a `package`, `has-core`, `adapters` and `test-frameworks` that fit the projects, as those of `package-publish` must, the `<PackageTags>` order, known British spellings in the tracked text files (a word list, not a dictionary), the README facts (the minimum of a test framework in every README, as in `TUnit 1.95.10 or later`, and the version of `MSTest.Sdk` in a project example equal its central version; the README of the TUnit adapter names every sibling package; the first `SECURITY.md` supported-versions row is the current `X.Y.x` line), the target frameworks (every project lists those of the TUnit adapter, or of the core without one, a Roslyn component `netstandard2.0`, and the .NET badge and requirements line of every README name the same .NET versions), `family_sync.py`'s template check, and typos with the family dictionary (`typos/family.toml`; a line ending in a `spellchecker:disable-line` comment is skipped) |
| `package-docs.yml` | input `package`; `contents: read`, `pages: write`, `id-token: write` | Build, Markdown pages from the repository files, `scripts/docs_linkcheck.py`, docfx, and on pushes the GitHub Pages deployment |
| `package-codeql.yml` | `contents: read`, `security-events: write`, `actions: read` | CodeQL for C# (the shipped projects, built) and the workflows, `security-extended` queries, `codeql/package-config.yml` |
| `package-zizmor.yml` | `contents: read`, `actions: read` | zizmor on the repository's workflows, blocking on any finding |

Two workflows stay in each repository on purpose:
- `dependency-review.yml`: its check, `Review dependency changes`, is a required status check. Inside a reusable
  workflow its name would change and block every repository's auto-merge until its ruleset is edited.
- `scorecard.yml`: OpenSSF Scorecard checks the workflow that publishes its results and does not document reusable
  workflows; a rejected publish would silently drop the score.

The family templates keep both identical across the repositories.

## The TUnit contract tests

`tests/TUnitContract/` is a small TUnit project with one test file per upstream fix that the family contributed to TUnit
or depends on. It references `TUnit`, `TUnit.Mocks` and `TUnit.FsCheck` at one exact version, so Renovate proposes each
new TUnit release as a pull request, and `tunit-contract.yml` shows on that pull request whether a fix has regressed.
This repository's Renovate configuration puts `TUnit.Mocks` and `TUnit.FsCheck` in the TUnit group, so one pull request
moves all three.

`TUnitContractMinimum` in `TUnitContract.csproj` is the oldest TUnit release with every fix the tests cover. Renovate
leaves it alone: a new test file for a newer fix raises it to the first release with that fix. A release build compares
the TUnit minimum of the package with it, so a package that does not take every TUnit release still runs the tests.
`tunit-contract.yml` runs the tests a second time on that release, so a test whose fix is newer fails its own pull
request when the property was not raised.

TUnit has its own tests for each of these fixes. These show that our packages can take a new TUnit release.

The workflow runs on every pull request, so its two checks (`TUnit contract (net10.0, Linux x64)` and
`TUnit contract (net11.0, Linux x64)`) can be required: Renovate then cannot merge a TUnit release that breaks the
contract into this repository. A package takes a TUnit update on its own CI; its release build runs the contract tests on
the TUnit minimum of the packed TUnit adapter before anything is published (see
[Releasing](#releasing-package-ciyml--package-publish)).

Run it locally with `dotnet run --project tests/TUnitContract -f net10.0` (or `net11.0`), and on the minimum with
`-p:TUnitVersion=` followed by the value of `TUnitContractMinimum`. The project treats warnings as errors, so a
regression in generated code fails the build; a runtime regression fails the test run.

| Test file | Pins | How |
| --- | --- | --- |
| `Pr5631_MockObsoleteTests.cs` | #5631: mocks of types with `[Obsolete]` members build without warnings | Compile time |
| `Pr5758_FsCheckCancellationTokenTests.cs` | #5758: FsCheck properties receive the test's `CancellationToken` | Runtime |
| `Pr5796_GeneratedHeaderTests.cs` | #5796: generated assertion code carries the auto-generated header, so CS1591 skips it | Compile time |
| `Pr5919_ValueTypeDefaultParameterTests.cs` | #5919: a value-type parameter default is emitted as `default` | Compile time and runtime |
| `Pr5920_TaskBoolEmitTests.cs` | #5920: `Task<bool>` assertions are emitted without an extra parenthesis | Compile time and runtime |
| `Pr5921_DualGenericEmitTests.cs` | #5921: an extension with its own type parameter gets one merged generic list | Compile time and runtime |
| `Pr5935_CovariantGenericMethodTests.cs` | #5935: a generic `[GenerateAssertion]` method on a non-sealed receiver binds with explicit type arguments | Compile time and runtime |
| `Pr5938_WaitsForCancellationTokenTests.cs` | #5938: `WaitsFor` and `Eventually` take a `CancellationToken` | Compile time and runtime |
| `Pr5940_ParamsCallerExpressionTests.cs` | #5940: `[CallerArgumentExpression]` is emitted before `params` | Compile time and runtime |
| `Pr7687_GenerateAssertionXmlDocsTests.cs` | #7687: generated extensions inherit the XML documentation of `[GenerateAssertion]` methods | XML documentation file |
| `Pr7692_AssertionExtensionXmlDocsTests.cs` | #7692: generated extensions inherit the XML documentation of `[AssertionExtension]` classes and their constructors | XML documentation file |
| `Pr7788_BecauseKeepsTheValueTests.cs` | #7788: awaiting a chain that ends in `.Because(...)` still gives the value of `HasSingleItem`, `Contains(predicate)`, `IsNotNull` and generated `AssertionResult<T>` assertions | Compile time and runtime |
| `Pr7793_ValueTypeAssertionResultTests.cs` | #7793: a `[GenerateAssertion]` method that returns `AssertionResult<T>` of a value type compiles, and awaiting it gives `T` | Compile time and runtime |
| `Pr7805_AsyncDelegateNullabilityTests.cs` | #7805: a lambda or method group that returns `Task<T>` of a non-nullable `T`, passed to `Assert.That`, compiles without CS8619 or CS8621, and `IsNotNull` on a nullable result still gives a non-nullable value | Compile time and runtime |
| `Pr7853_CompletesWithinTests.cs` | #7853: `CompletesWithin` on a `Task<T>`, or on a function returning one, gives the result; a canceled task or action is reported as canceled; a function that blocks past the limit fails, with a later fault as inner exception; a limit under a millisecond passes only finished work; the failure names the assertion; a passing call stops its timer | Compile time and runtime |
| `Pr7956_QueuedPreWorkTests.cs` | #7956: the check behind `HasProperty(...)` and `ContainsKey(key).And.Value` still runs when the next assertion maps the value | Runtime |
| `Pr7958_AndOrAcrossMappedContextTests.cs` | #7958: `.And` and `.Or` keep their meaning, the combined expectation and the awaited value when the next assertion maps the value | Runtime |
| `Pr7984_MatchesModifiersTests.cs` | #7984: `IgnoringCase()` and `WithOptions(...)` apply on `Matches(...)` and `DoesNotMatch(...)` | Runtime |
| `Pr8007_InnerAssertionsInMultipleTests.cs` | #8007: an assertion that runs other assertions sees their failures inside `Assert.Multiple()` | Runtime |
| `Pr8015_EventsInsideATestTests.cs` | #8015: a test adds a handler to its own events from inside the test, and it runs for that test only | Runtime |
| `Pr8076_AndOrIntoParseAndPropertyTests.cs` | #8076: `.And` and `.Or` keep their meaning before `WhenParsedInto<T>()` and `HasProperty(...)` | Runtime |
| `Pr8080_WaitsForRereadsTests.cs` | #8080: `WaitsFor(...)` on a mapped value reads the source again on every attempt, and a failed conversion leaves no value for what follows `.Or` | Runtime |
| `Pr8111_ThrowingSourceTests.cs` | #8111: `IsBetween(...)`, string `IsEqualTo(...)` and `EqualsExact(...)` fail when the delegate threw, and `.And`/`.Or` chains keep the exception | Runtime |
| `Pr8118_FailureKeepsTheExceptionTests.cs` | #8118: generated assertions, `ThrowsNothing()` and the synchronous `Assert.Throws(...)` keep the exception as inner exception, and `Assert.Throws<AssertionException>(...)` fails when nothing was thrown | Runtime |
| `Pr8121_NullAndEmptyInMessagesTests.cs` | #8121: a failure message says `null` for a null value and shows an empty string as `""`, also in a list of items | Runtime |
| `Pr8146_IsInListsTheItemsTests.cs` | #8146: `IsIn(...)` and `IsNotIn(...)` list the items they compared, read a lazy sequence once and no further than `Contains` does, and give the result of `Contains` | Runtime |
| `Pr8183_AssertionExtensionAttributesTests.cs` | #8183: the methods generated for an `[AssertionExtension]` class carry its `Obsolete`, `EditorBrowsable`, `RequiresUnreferencedCode` and `RequiresDynamicCode` attributes, or those of the constructor they call, and a class that is obsolete as an error builds | Compile time and runtime |

Not covered: #5652 (`FlowSuppressingHostedService` forwards disposal). The type is `internal` to `TUnit.AspNetCore.Core`,
so only its own test project can reach it, and observing the fix through the public surface needs an ASP.NET Core
application entry point and a test host, which is more than a contract test should carry.

## The Renovate preset

`renovate/family.json` is the Renovate configuration of every package repository. A repository's
`.github/renovate.json` only extends it:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": [
    "github>JohnVerheij/assertions-ci//renovate/family"
  ]
}
```

It reads the preset from this repository's default branch, so a Renovate change lands once for all repositories.
Besides the shared rules (semver for NuGet, a group for each test framework, auto-merge of non-major updates, the commit
conventions), it has four family rules:
- **Version literals of the test frameworks:** the `TUnit X.Y.Z or later` line of every README, the smoke test's `TUnit`
  reference and the bug-report form move in the same pull request as `Directory.Packages.props`. So do the lines for
  MSTest (also `<Project Sdk="MSTest.Sdk/X.Y.Z">` in a README), NUnit and xUnit.net v3.
- **Packages that ship one version per .NET release** (`Microsoft.AspNetCore.*`, `Microsoft.Bcl.*`,
  `Microsoft.Extensions.*`, `System.Numerics.Tensors`): no major updates. Each target framework takes the version of
  its own .NET release (a conditional `ItemGroup` per framework in `Directory.Packages.props`), so a new major belongs
  to a new target framework, added by hand under the TFM policy, and never to an existing entry. Minor and patch
  updates stay automatic within each line. The .NET release gate checks what ships, for every runtime package, not
  only these names.
- **The SDK and SourceLink** (`dotnet-sdk`, `Microsoft.SourceLink.GitHub`): a major update waits for approval in the
  Dependency Dashboard, because it comes with a new .NET release.
- **Roslyn components** (`src/*.Generator/*.csproj`, `src/*.Analyzers/*.csproj`, `src/*.CodeFixes/*.csproj`): no updates
  of `Microsoft.CodeAnalysis.CSharp`, `Microsoft.CodeAnalysis.CSharp.Workspaces` and the packages they build on. Such a
  project references Roslyn below the central version on purpose: a compiler loads it only when that version is at or below its own, and the oldest
  supported SDK (.NET 10) ships Roslyn 5.0. An update would pass CI, which builds with the newest SDK, and drop the
  component for every older SDK; the version is raised by hand when the oldest supported SDK moves. The central
  version, which the test projects use, stays automatic.

## Family templates

`templates/package/` holds the files every package repository shares, at their path in the repository: the
`.gitattributes` and `.gitignore`, `Directory.Build.props` and `Directory.Build.targets`, the community files,
`CONVENTIONS.md` (the code conventions of the family), the docs-site files, the Renovate configuration, the workflow
callers, and the `NuGet.config` of every smoke test (at `tests/{{Smoke}}/`). The callers are stored as
`<name>.yml.template`, so no tool in this repository (actionlint, zizmor, CodeQL) reads them as workflows, and
`docs/docfx.json` as `docfx.json.template`, because its `{{packages}}` line is not valid JSON; `family_sync.py` writes them
without the suffix. This repository's own Renovate configuration adds the templates to its
GitHub Actions files, so their action pins stay current, and leaves the `{{assertions-ci}}` placeholder alone.
Placeholders:

| Placeholder | Value |
| --- | --- |
| `{{Package}}` | The package name without `.TUnit`, from `src/<Package>.TUnit/`, or from `src/<Package>/` in a repository without a TUnit adapter |
| `{{repository}}` | The name of the repository: `<Package>.TUnit`, or `<Package>` without a TUnit adapter |
| `{{Smoke}}` | In a template's path: the template is written for each smoke test project, and `{{Smoke}}` is its name, also in the text |
| `{{domain}}` | The documentation domain, the lowercase package name plus `.dev` |
| `{{assertions-ci}}` | The assertions-ci pin of the repository's own `ci.yml` (`<sha> # vX.Y.Z`), so every caller uses the same commit |
| `{{packages}}` at the start of a line | The line is written for each package the repository ships, the core first, with `{{package}}` its name and `{{comma}}` a comma, except in the last line |

```bash
python3 path/to/assertions-ci/scripts/family_sync.py            # check (exit 1 on drift)
python3 path/to/assertions-ci/scripts/family_sync.py --write    # update the repository
```

The check reports every template file that is missing or differs, every obsolete file (the old copies of the scripts
and of the CodeQL configuration), and every local tool missing from `.config/dotnet-tools.json`
(`dotnet-reportgenerator-globaltool`, `cyclonedx`, `docfx`). Pinned versions of other actions are not compared,
because Renovate updates them per repository; `--write` keeps the repository's own pins. The assertions-ci pins of the
callers are compared: each must equal the pin in `ci.yml`, and `--write` sets it. Renovate moves all of them in the same
pull request. `package-lint.yml` runs the check.

A template is shared as a whole: the check reports a local change and `--write` overwrites it. A change one repository
needs goes into the template, and so into every repository. What belongs to one repository stays in the files the
templates leave alone: the project files, `Directory.Packages.props`, `ci.yml` and `release.yml`.

When a template changes in a new assertions-ci release, the Renovate pull request that moves a repository's pin shows
the drift in its lint run. Run `family_sync.py --write` on that pull request's branch and commit the result.

### Adopting 1.4.0 in a package repository

1. Move the pin in `ci.yml` and `release.yml` to the 1.4.0 commit (or take Renovate's digest pull request).
2. Run `family_sync.py --write`, then add any local tool it still reports (`dotnet tool install --local <tool>`).
   The `Directory.Build.props` template sets `LangVersion` 15.0, which needs the .NET 11 SDK, so move `global.json`
   to SDK 11 in the same step. It changes only the C# the source may use: the packages still target `net10.0` and
   `net11.0`, and a C# 15 feature that needs .NET 11 types fails the `net10.0` build.
3. Run `family_lint.py` and fix what it reports (British spellings, the TUnit minimum, the family list, the
   `SECURITY.md` table).
4. The checks of the support workflows get the caller's job as a prefix: `Family lint` becomes `lint / Family lint`,
   and likewise `docs / Build docs`, `codeql / Analyze (csharp)` and `zizmor / Audit GitHub Actions workflows`. None of
   them is a required check today; a ruleset that requires one must name the new check, or every pull request waits
   for a check that never reports.
5. Allow the typos action: in **Settings → Actions → General**, under "Allow select actions", add `crate-ci/typos@*`.
   A repository that allows only its own, GitHub's and Marketplace-verified actions refuses to start the lint
   workflow otherwise (`startup_failure`: "The action crate-ci/typos@... is not allowed"). Then fix what typos
   reports. A word that is correct in the family goes into `typos/family.toml` here, for all repositories.
6. Build the README samples locally (see [README code samples](#readme-code-samples): pack with a version that no
   release has) and fix the samples or add
   `tests/ReadmeSamples.Prelude.cs`; mark what cannot compile `no-compile`. When every sample compiles, set
   `readme-samples: enforce` in `ci.yml` and `release.yml`.
7. To target .NET 11 next to .NET 10, see [Target frameworks](#target-frameworks).

### Adopting 1.5.0 in a package repository

1. Move the pins to the 1.5.0 commit (or take Renovate's digest pull request).
2. Run `family_sync.py --write`. It adds `.config/apicompat-excluded-attributes.txt` and the item in
   `Directory.Build.targets` that passes it to package validation.
3. Pack both packages once with `-p:ApiCompatGenerateSuppressionFile=true` and commit the regenerated
   `CompatibilitySuppressions.xml` files: their `CP0015` entries for `GenerateAssertionAttribute` and the state
   machine attributes are gone. Without this step the suppression check fails the build, because pack changes the
   committed files.
4. A README with a fence line that has text after it, or a block that never closes, now fails the README samples step
   (and the docs link check for the root README). Put the closing fence on its own line.

### Adopting 1.6.0 in a package repository

1. Move the pins to the 1.6.0 commit (or take Renovate's digest pull request).
2. Run `family_sync.py --write`. It writes `CONVENTIONS.md` from the template: the copies had three versions of the
   TFM policy section, now one.
3. Run `family_lint.py`. It now reports a project whose target frameworks differ from the adapter's, and a README
   whose `.NET` badge or requirements line does not name every target framework (for example a badge that still says
   `.NET-10.0` next to `net10.0;net11.0`). Fix what it reports.
4. The .NET release gate runs in `package-ci.yml` without any change in the repository. It fails when a runtime,
   ASP.NET Core or extensions package that reaches consumers of a target framework comes from a newer .NET release;
   give that framework the version of its own release in `Directory.Packages.props`.

### Adopting 1.8.0 in a package repository

1. Move the pins to the 1.8.0 commit (or take Renovate's digest pull request).
2. Run `family_sync.py --write`. It writes `tests/<Package>.TUnit.SmokeTest/NuGet.config` from the template. The
   copies told a developer to run "the same pack command before restore": a pack without a version, so under the
   version in the project file, which is a release's. The template packs with a new `99.0.0-local` version each time
   and gives the smoke test that version (see [README code samples](#readme-code-samples) for why). The source
   mapping is unchanged.

### Adopting 1.9.0 in a package repository

1. Move the pins to the 1.9.0 commit (or take Renovate's digest pull request).
2. Run `family_sync.py --write`. It writes `CONVENTIONS.md` from the template, which now names the exception for a
   Roslyn component. A repository with a source generator or analyzer project (`<IsRoslynComponent>true</IsRoslynComponent>`,
   `netstandard2.0`) passes the lint from this version on.

### Adopting 1.14.0 in a package repository

1. Fix what fails on Windows or macOS first, on a branch whose `ci.yml` pins the 1.14.0 commit: the two new jobs run
   the suites there for the first time.
2. In the ruleset of `main`, just before merging the pull request that moves the pins to 1.14.0 (Renovate's digest
   pull request, or your own), swap the required check `ci / Build, test & pack` for `ci / Build, test & pack (Linux)`
   and add `ci / Test (Windows)`, then merge right away. Before the edit, that pull request waits for a check that
   never reports; after it, every other open pull request does until it runs on 1.14.0. `ci / Test (Windows)` is
   required from the start because Renovate merges on the required checks alone: a dependency update that breaks on
   Windows would otherwise merge, and show only when the next release fails.
3. Leave `ci / Test (macOS)` out of the required checks. GitHub has far fewer macOS runners than Linux and Windows
   ones: a macOS job can wait a long time, or fail without having started ("The job was not acquired by Runner of type
   hosted even after multiple attempts"), and a required one would hold every pull request until it runs. It still
   runs on every pull request and on `main`, and a release waits for it, so a break on macOS shows before it ships.
   A macOS job that failed without having started says nothing about the code: re-run it.

### Adopting 1.15.0 in a package repository

Nothing to do: Renovate's update of the pins is enough. The upload job is now named `Upload coverage` (without
`(Linux)`); the family's rulesets do not require it, but a ruleset that does must require the new name. Codecov then
counts the code that only runs on Windows or macOS.

A package that needs no macOS run can now pass `test-macos: false`, in `ci.yml` and `release.yml` (see [Jobs](#jobs)).

### Adopting 2.0.0 in a package repository

The input `test-macos` is gone, and two required checks have a new name, so Renovate's update of the pins needs a commit
next to it and a change of the ruleset.

1. In `ci.yml` and `release.yml`, on the pull request that moves the pins to 2.0.0: remove `test-macos: false`. A package
   that tested on macOS until now, without that line, passes `test-macos-arm64: true`; without it, it no longer does. One
   whose results can differ on an ARM processor can add `test-linux-arm64: true` (see [Jobs](#jobs)). In `release.yml`,
   give the publish job `timeout-minutes: 30`: the tag check can now wait for GitHub. That check also needs a ruleset
   that keeps the tags as they are (see [Repository setup for releases](#repository-setup-for-releases)).
2. Run `family_lint.py`. It now reports an input that `ci.yml` and `release.yml` do not both pass, a project file whose
   `<Version>` differs from the others or is behind `CHANGELOG.md`, and an `[unreleased]` link that does not compare from
   the newest version.
3. In the ruleset of `main`, just before merging that pull request, swap the required checks:
   `ci / Build, test & pack (Linux)` for `ci / Build, test & pack (Linux x64)`, and `ci / Test (Windows)` for
   `ci / Test (Windows x64)`. A package with `test-linux-arm64: true` adds `ci / Test (Linux ARM64)`. Then merge right
   away: before the edit that pull request waits for checks that never report, and after it every other open pull request
   does, until it runs on 2.0.0.

## Using `dependency-graph.yml`

GitHub's dependency graph doesn't resolve centrally managed NuGet versions: the static parse of the csproj files
lists packages without versions and without transitive packages. So Dependabot can't match advisories to the real
versions. `dependency-graph.yml` submits the resolved graph instead:
- **detect** (read-only): a `--locked-mode` restore, then `scripts/dependency_snapshot.py` reads every
  `project.assets.json` under `src/` and `tests/`. It writes one manifest per project: every package with its exact
  version, direct or indirect. Packages that reach consumers of a `src/` project are `runtime`; analyzers,
  build-time packages and everything in test projects are `development`.
- **submit** (`contents: write`): posts the snapshot to the dependency submission API. It runs no project code.
  Each submission replaces the previous one.

Add a job to the repository's `ci.yml`. It runs on pushes to `main` only:

```yaml
  dependency-graph:
    # Submits the resolved NuGet dependencies (exact versions, transitive included) to the dependency graph,
    # so Dependabot alerts see the real versions.
    if: github.event_name == 'push'
    uses: JohnVerheij/assertions-ci/.github/workflows/dependency-graph.yml@<commit-sha> # vX.Y.Z
    permissions:
      contents: write   # dependency submission API; the detect job itself only reads
```

## Releasing: `package-ci.yml` + `package-publish`

A release has two jobs in the package repository's own `release.yml`:

1. **build**: `package-ci.yml` with `release: true`.
   - It runs every CI gate (tests, coverage, license gate, smoke test, Native AOT) on the exact packages that
     ship, the tests on Windows and on the other systems of the package, and the TUnit contract tests on the
     TUnit minimum of the packed TUnit adapter.
   - It adds the version gate, the release notes, and a CycloneDX SBOM and an OpenVEX document per package.
   - It uploads all of it with a `SHA256SUMS` file as the `release-packages` artifact.
   - The job can only read the repository, so build and test code never runs next to a publishing credential.
2. **publish**: the `package-publish` action, in a job with the `nuget` environment and the write permissions.
   It runs no project code:
   - checks the tag and the release files;
   - attests provenance and SBOMs;
   - pushes to nuget.org through Trusted Publishing;
   - creates the GitHub release.

   Because the action runs inside the caller's job, the OIDC token, the NuGet Trusted Publishing policy and the
   attestation signer identity all belong to the package repository.

A manual run (`workflow_dispatch`) is a dry-run: only the build job runs. Its `release-packages` artifact shows
exactly what a release would publish.

```yaml
name: Release

on:
  push:
    tags:
      - 'v[0-9]+.[0-9]+.[0-9]+'
      - 'v[0-9]+.[0-9]+.[0-9]+-*'
  workflow_dispatch:   # dry-run: the build job only, nothing is published

permissions:
  contents: read

concurrency:
  group: release-${{ github.ref }}
  cancel-in-progress: false   # never cancel an in-progress release

jobs:
  build:
    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@<commit-sha> # vX.Y.Z
    with:
      package: LogAssertions
      release: true
    permissions:
      contents: read
      id-token: write   # ceiling for the Codecov job, which a release skips; the build job itself only reads

  publish:
    name: Publish
    needs: build
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
    timeout-minutes: 30   # when GitHub is busy, each of the seven reads of the tag check can take almost three minutes
    permissions:
      contents: write       # GitHub release
      id-token: write       # NuGet Trusted Publishing and Sigstore signing
      attestations: write   # provenance and SBOM attestations
    environment:
      name: nuget
      url: https://www.nuget.org/packages/LogAssertions/
    steps:
      - name: Publish
        uses: JohnVerheij/assertions-ci/.github/actions/package-publish@<commit-sha> # vX.Y.Z
        with:
          package: LogAssertions
          version: ${{ needs.build.outputs.version }}
          checksum: ${{ needs.build.outputs.checksum }}
```

A repository without a core package passes `has-core: false` to both `package-ci.yml` and `package-publish`, and one
with other adapters than TUnit passes `adapters` to both. One that tests in more frameworks (`test-frameworks`) or on
more systems (`test-macos-arm64: true`, `test-linux-arm64: true`) passes that to `package-ci.yml` only, here and in
`ci.yml`.

### What the build job adds with `release: true`

1. **Version gate.**
   - On a tag `v<version>`, the csproj file of every package must declare `<Version>` `<version>`.
   - On a branch (a dry-run), they must agree with each other.
2. **Release notes** from the `## [<version>]` section of `CHANGELOG.md`; a missing or empty section fails.
3. **SBOM and VEX** per package, after all gates passed:
   - a CycloneDX 1.6 SBOM, with build-time packages listed with scope `excluded`;
   - an OpenVEX document with no statements yet.
4. **`SHA256SUMS`** over all release files. Its own hash is the `checksum` output.

The test jobs, on Windows and on the other systems of the package, run in a release build too, and the publish job waits
for them. Another job runs the [TUnit contract tests](#the-tunit-contract-tests) on the minimum TUnit version that the
packed TUnit adapter declares, on `net10.0` and `net11.0`: that is the version consumers get. A release raises it, so a
regression stops the release here. When the minimum is older than `TUnitContractMinimum` of the contract tests, they
are skipped with a notice: that version does not have every fix yet. The adapter declares one inclusive minimum for
every TUnit dependency in every target framework, as central package management gives it; anything else fails the
release build before the contract job.

### What `package-publish` does

1. Checks that the tag is an annotated tag with a signature GitHub verifies, that it still points to the commit
   the build job built, that this commit is on the default branch, and that an active ruleset stops moving and deleting
   the tag, so that it is the same one until the GitHub release is there. At the end it reads the tag once more, as a read
   that is tried again can take minutes (`scripts/verify_tag.py`).
2. Downloads the artifact, which fails on a digest mismatch with the artifact store. Then it checks the
   `SHA256SUMS` hash against the build job's `checksum` output, checks every file against `SHA256SUMS`, and
   requires exactly the expected set of files.
3. Checks that a package of this version that is already on nuget.org was built from this commit. When the tag was
   replaced after a push, the packages on nuget.org are of the first commit, and those of the GitHub release would be of
   the second (`scripts/published_version.py`). For some minutes after a push nuget.org does not show a package yet, and
   the check does not see it; the push then stops the release (step 5).
4. Attests build provenance for every `.nupkg` and `.snupkg`, and the CycloneDX SBOM of each `.nupkg`.
5. Pushes to nuget.org with `NuGet/login` (Trusted Publishing; no API key secret). A package that step 3 found on
   nuget.org is skipped, so a re-run is safe. When nuget.org has one that step 3 did not see, the job fails: run it again
   once nuget.org shows the package, so that its commit is compared.
6. Creates the GitHub release with the packages, SBOMs, VEX documents, `RELEASE_NOTES.md`, `SHA256SUMS` and the
   provenance bundle attached. Every file `SHA256SUMS` lists is attached, so `sha256sum --check SHA256SUMS` works on
   the downloaded assets. `gh` creates a draft, uploads the assets and then publishes, so immutable releases work. A version
   with a `-` suffix becomes a prerelease.

The provenance bundle `<Package>.<version>.intoto.jsonl` is the Sigstore bundle of the provenance attestation.
With it, a package can be verified offline as well:

```shell
gh attestation verify LogAssertions.TUnit.0.13.0.nupkg --bundle LogAssertions.0.13.0.intoto.jsonl \
  --repo JohnVerheij/LogAssertions.TUnit
```

| Input | Default | Meaning |
| --- | --- | --- |
| `package` | (required) | Package name without the `.TUnit` suffix |
| `has-core` | `'true'` | `'false'` when the repository ships no framework-agnostic core |
| `adapters` | `TUnit` | The `adapters` of `package-ci.yml` |
| `version` | (required) | The build job's `version` output |
| `checksum` | (required) | The build job's `checksum` output |

### Preview versions

A package can publish a preview of its next version, so consumers try a feature before it is final:
`0.12.0-preview.1`, then `-preview.2` and so on. It is released like any other version: the `<Version>` of every project
under `src/`, a CHANGELOG section with a footer link, the `[unreleased]` link that compares from it, and a signed tag
`v0.12.0-preview.1`. On GitHub it becomes a prerelease, and nuget.org offers it only to a project that names the version or
asks for prereleases.

- The family lint accepts only the suffix `-preview.N`, counted from 1.
- The package's assertions-ci pins are at 1.12.0 or later, and stay there: an older family lint rejects the CHANGELOG
  heading of a preview.
- The supported-versions table in SECURITY.md keeps naming the latest release. The lint takes that from CHANGELOG.md; it
  does not look at nuget.org.
- The section of the final version describes the whole change, for a consumer that skipped the previews. The dependency
  minimum gate compares it with the release before it, so it also names the minimums that a preview already raised. The
  sections of the previews stay.
- A preview cannot be deleted from nuget.org, only unlisted, so it meets the same gates as a release.

### Repository setup for releases

Besides the CI contract above:
- **Tool manifest:** `.config/dotnet-tools.json` includes `cyclonedx`.
- **NuGet:** a Trusted Publishing policy on nuget.org for `release.yml` with environment `nuget`.
- **Signed tags:** release tags are signed annotated tags (`git tag -s`).
- **Tag ruleset:** an active ruleset for the tags `v*` with *Restrict updates* and *Restrict deletions*. A release checks
  the two rules; GitHub does not show it who may bypass them.
- **Repository settings:**
  - *Enable release immutability*, so a published release's assets and tag can't change.
  - Limit the `nuget` environment's deployments to tags matching `v*.*.*`.

## Versioning

Releases are signed tags (`vX.Y.Z`); see [CHANGELOG.md](CHANGELOG.md). Callers pin a release by its commit SHA with
the tag as a comment, which keeps the reference immutable and lets Renovate propose updates. The workflow checks out
`scripts/` at its own commit (`job.workflow_sha`), and `package-publish` runs the scripts from its own download,
so the scripts always match the pinned version.

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## License

[MIT](LICENSE)
