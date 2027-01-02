# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **The analyzers run on the README samples**, with their default settings, as in a consumer's project. A TUnit assertion
  without `await` only gave a warning, as the samples counted as generated code. The use of something obsolete is an error now.

### Fixed

- The `using` directives of a README sample can name what the sample declares: a type, as in `using static Helpers;`, or a
  namespace. They can also stand together on a line, take two lines, and have an alias of any type, also with `unsafe`.
- A README sample can have the same `using` alias as a `global using` in another sample, or one with the same name for
  something else. Two samples can have the same `global using` of something that each of them declares.
- An assembly attribute in a README sample can use the types of `ReadmeSamples.Prelude.cs`, and a type of its own sample by
  its short name with a `using` for its namespace. A type that is missing in one of the samples with the same attribute is
  an error there. Only the first of those samples was checked.
- These can be in a README sample: a line with only a string, the value of a property or a call on the line after its `}`, a
  variable with the name `record` or `with`, and a type with the name `Sample`.
- A README sample can declare a `union` and a `closed` class, new in C# 15.
- A `#nullable` or `#pragma warning` in a README sample holds for the code after it. It could count for other code, as the
  parts of a sample change places.
- The README samples take the version of a package from a `<Version>` element too, and a `PackageReference` with `Update` or
  `Remove` in a smoke test project is a clear error.

## [2.1.0] - 2027-01-02: packages and tests for more test frameworks

Minor release. The defaults stay as they are, so a package repository changes nothing but its pins, which Renovate updates.
No job has a new name, and what the family templates write for a repository with a TUnit adapter stays the same.

### Added

- **Packages for more test frameworks.** `package-ci.yml` and `package-publish` have an input `adapters`, the test
  frameworks with a package of their own. The default is `TUnit`; with `adapters: MSTest NUnit` the repository ships
  `<Package>.MSTest` and `<Package>.NUnit`, each with its own test project and smoke test. The input `test-frameworks` of
  `package-ci.yml` is for a core package that works in a test framework as it is: it adds a test project and a smoke test
  for that framework, without a package (see [More test frameworks](README.md#more-test-frameworks)).
- **A smoke test can opt out of the Native AOT gate** with `<SmokeNativeAot>false</SmokeNativeAot>`, for a test framework
  that cannot run natively. The run shows it as a notice, and at least one smoke test must run natively.
- **README samples per test framework.** A sample compiles against every smoke test project, and one that starts with
  ` ```csharp NUnit ` against that of NUnit only. `tests/ReadmeSamples.Prelude.<name>.cs` declares what the samples use in
  one test framework. More than one sample can have the same assembly attribute, and a file-scoped namespace can follow it.
- **The lint compares `ci.yml` with the projects**: `package`, `has-core`, `adapters` and `test-frameworks` must name what
  `src/` and `tests/` have, as a project that they leave out would ship and run nowhere. The same for the first three in the
  call of `package-publish` in `release.yml`, so that a wrong one does not first show in a release. As for `package-ci.yml`, the
  lint reports a call of `package-publish` that it cannot read, and an expression in one of those inputs.
- **The lint knows MSTest, NUnit and xUnit.net v3**: the first package tag, and the minimum in the READMEs, as in
  `NUnit 5.1.0 or later` or `<Project Sdk="MSTest.Sdk/4.5.3">`, against the central version. The Renovate preset updates
  those lines in the pull request that updates the framework, and groups the packages of MSTest, those of xUnit.net v3, and
  NUnit with NUnitLite. A test framework with a package must have a central version in `Directory.Packages.props`.
- **The lint reports a repository without a package**, for which it could compare nothing.
- **The family templates fit a repository without a TUnit adapter.** The `NuGet.config` of the smoke test is written for
  each smoke test project, and the documentation site covers every package.

### Changed

- The core suite and the adapter suite run in one step, `Test suites`, with a group in the log for each project and
  framework. The jobs of `package-ci.yml` have the same names, so no ruleset of a package repository changes.
- The .NET versions can be on any of the requirements lines of a README. Each such line had to name them, which a README with
  a line per test framework cannot do well.
- The dependency minimum gate checks no dependency on another package of the same build. It only left out the core package.
- The README sample project is in a folder per test framework, with a folder per target framework for the samples:
  `tests/.readme-samples/TUnit/net10.0/`. It takes the SDK that the smoke test project names in the `Sdk` attribute or in an
  `<Sdk>` element; an import of an SDK there is an error.
- A README sample can have an `#if` anywhere, and each target framework gets the lines that compile there. Only a few places
  worked before. A `/* comment */` can stand anywhere too, also over more than one line.
- `package-docs.yml` builds the one solution file of the repository, whatever its name.

### Fixed

- With `readme-samples: report`, an error of an analyzer whose code has small letters, such as `xUnit1000`, was missing from
  the annotations and the job summary.
- An attribute in a README sample can stand on the same line as its type or member. Such a type was not at the top level, and
  the lines after such a member counted as part of it.

## [2.0.0] - 2026-12-26: every system by its own input, and a stricter release

Major release. The input `test-macos` is gone, and two jobs that rulesets require have a new name. So Renovate's update of
the pins needs a commit next to it, and the ruleset of `main` changes just before that pull request is merged:
`ci / Build, test & pack (Linux x64)` and `ci / Test (Windows x64)` replace `ci / Build, test & pack (Linux)` and
`ci / Test (Windows)`. A release also needs a ruleset that keeps the tags as they are (see
[Adopting 2.0.0](README.md#adopting-200-in-a-package-repository)). No shared file changes, so `family_sync.py` has nothing
to write.

### Added

- **Reads from the network are tried again.** The dependency minimum gate and the check of a release's tag read
  nuget.org and GitHub, and one busy answer (HTTP 408, 429 or 5xx) or broken connection used to count as a failure.
  They now try three more times, after 5, 15 and 30 seconds (`scripts/http_retry.py`). As that can take minutes,
  `scripts/verify_tag.py` reads the tag once more at the end, and fails when it was moved in the meantime.
- **A release compares its version with nuget.org** (`scripts/published_version.py`, in `package-publish`). nuget.org never
  replaces a version. When a tag was replaced after its packages were pushed, nuget.org kept those of the first commit,
  and the GitHub release got those of the second. That is an error now, before anything is published. nuget.org does not
  show a package for some minutes after its push, so the push now skips only a package that this check saw. For any other
  one that nuget.org has already, the job fails: run it again once nuget.org shows the package.
- **A release needs a tag that is kept as it is.** `scripts/verify_tag.py` fails when no active ruleset of the repository
  stops moving and deleting the tag. A moved tag could give the GitHub release another commit than its packages, also when
  a release is started again (see [Repository setup for releases](README.md#repository-setup-for-releases)).
- **The NuGet package validation runs again** when all it reports is addresses that gave no answer for a moment, such
  as a source file on GitHub (HTTP 503): after 15, 30 and 60 seconds, with no new run after five minutes. A missing
  source file (HTTP 404) and any other error still fail at once. A project or repository page that cannot be read runs
  again too, as the tool does not say why; when that does not help, the error says to check the address.
- **Three lint checks for a release.** The `[unreleased]` link of the CHANGELOG must compare from the newest version in
  the file. All projects under `src/` must have the same `<Version>`, once, in the form `1.2.0` or `1.2.0-preview.1`, and
  not behind the CHANGELOG. And `ci.yml` and `release.yml` must pass the same inputs to `package-ci.yml`, except `release`,
  so that a release passes the gates and the systems of CI. The lint reads that call in the form the README shows and
  reports any other YAML form, such as quoted keys, `with: { ... }` or a `>` block, and an expression (`${{ ... }}`) as a
  value, which can be another one in a release. Only the `uses:` line of the call and comment lines may name
  `package-ci.yml`: any other line with that name is reported too, as it could be a call in another form. When only one of
  the two files has the call, also because the other one is missing, that is reported as well.
- **`test-linux-arm64: true`** in `package-ci.yml` adds `Test (Linux ARM64)`, for a package whose results can differ on an
  ARM processor. It runs the suites without coverage.

### Changed

- **Every system is turned on in the same way.** The suites always run on Linux x64 and Windows x64, and on any other
  system when its own input is `true`. `test-macos-arm64`, `false` unless a package sets it, replaces `test-macos`, which
  was `true` unless a package turned it off. A package that tested on macOS by default must now ask for it.
- **The jobs name their system and processor**: `Build, test & pack (Linux x64)`, `Test (Windows x64)`,
  `Test (macOS ARM64)`, `Test (Linux ARM64)` and `TUnit contract (Linux x64)`. A ruleset that requires the old names must
  require the new ones. The test jobs of this repository are renamed in the same way.
- **`expected-package-files`** looks in every packed package, where it looked in the adapter package only. A package whose
  analyzers are in its core package can now have them checked too. A file such as `build/<package>.targets` must be in the
  package of that name, as NuGet imports it from no other (`scripts/package_files.py`).
- **The version gate of a release** reads `<Version>` as a property only: one inside a `PackageReference` no longer counts.
  A property inside a `<Choose>` does, and so does an empty one: after another `<Version>` it takes that version away. A
  project file with the XML namespace of MSBuild is read too.
- **`scripts/nuget_validation.py`** replaces `nuget_validation_report.py`: it runs the tool itself instead of reading
  the file the tool wrote.

## [1.15.0] - 2026-12-22: coverage from Windows and macOS, and an optional macOS job

Minor release. A package repository adopts it through Renovate's update of its pins and changes nothing else (see
[Adopting 1.15.0](README.md#adopting-1150-in-a-package-repository)). One that comes from 1.13.0 or earlier still makes
the ruleset change of 1.14.0 at that moment (see [Adopting 1.14.0](README.md#adopting-1140-in-a-package-repository)). No
shared file changes, so `family_sync.py` has nothing to write.

### Added

- **`test-macos: false`** in `package-ci.yml` leaves out `Test (macOS)`, for a package with nothing that differs on
  macOS: its pull requests and releases then do not wait for a macOS runner. The default is `true`, so nothing changes
  for a package that does not pass it.

### Changed

- **Coverage from Windows and macOS.** `Test (Windows)` and `Test (macOS)` run the core and adapter suites with
  coverage outside a release, and the upload job sends the reports of the three systems to Codecov in one upload, so
  Codecov counts the code that only runs on Windows or macOS. The coverage thresholds still apply to the Linux report
  only, and a release build collects nothing on the two systems.
- **`Upload coverage (Linux)` is now `Upload coverage`** and waits for the test jobs. It also runs when one of them
  failed or never got a runner, or when a report could not be downloaded, and uploads the reports there are. A ruleset
  that requires the old name must require the new one; the family's rulesets do not.

## [1.14.0] - 2026-12-21: the tests on Windows and macOS, and each job named with its system

Minor release. A package repository adopts it through Renovate's update of its pins, with one change to its ruleset at
that moment: just before merging the pin update, swap the required check `ci / Build, test & pack` for
`ci / Build, test & pack (Linux)` and add `ci / Test (Windows)`. `ci / Test (macOS)` runs on every pull request and a
release waits for it, but it is not required: GitHub's macOS runners are scarce, so it can wait long for one (see
[Adopting 1.14.0](README.md#adopting-1140-in-a-package-repository)). No shared file changes, so `family_sync.py` has
nothing to write. All nine package repositories pass the new jobs without a change.

### Added

- **The tests on Windows and macOS.** `package-ci.yml` has a test job per system, `Test (Windows)` and
  `Test (macOS)`: each builds the repository and runs the core, adapter and snapshot suites on every target framework,
  as the Linux job does, without coverage. Coverage, pack, the smoke test, the Native AOT gate and the release files
  stay in the Linux job. A release build runs the two jobs as well, so a failure on either system stops the release.

### Changed

- **Every job of `package-ci.yml` names its system:** `Build, test & pack` is now `Build, test & pack (Linux)`, and
  likewise `TUnit contract (Linux)` and `Upload coverage (Linux)`. A ruleset that requires `ci / Build, test & pack`
  must require `ci / Build, test & pack (Linux)` instead, and `ci / Test (Windows)` with it; see
  [Adopting 1.14.0](README.md#adopting-1140-in-a-package-repository).
- **The target frameworks** of the test projects are read by the shared script `scripts/target_frameworks.sh`, in the
  Linux job and the new test jobs alike. It also takes the carriage return that `dotnet msbuild` prints on Windows.

## [1.13.0] - 2026-12-21: a TUnit contract minimum, and the docs API link without a warning

Minor release. A package repository adopts it through Renovate's update of its pins and needs one thing:
`python3 .assertions-ci/scripts/family_sync.py --write` for the changed `docs/toc.yml`, because the family lint fails
until the shared files match the templates. A release build now runs the TUnit contract tests whenever the package's
TUnit minimum is 1.95.9 or later, not only when it is the newest TUnit release.

### Added

- **TUnit contract test for #8183**, on TUnit 1.95.9, the first release with it. It pins that the extension methods
  generated for an `[AssertionExtension]` class carry the `Obsolete`, `EditorBrowsable`, `RequiresUnreferencedCode` and
  `RequiresDynamicCode` attributes of the class or of the constructor they call, with their message, error flag,
  diagnostic id and Url, and that a class marked obsolete as an error builds. It fails on TUnit 1.95.8.

### Fixed

- **A release compares the TUnit minimum of the package with `TUnitContractMinimum`**, a new property of
  `tests/TUnitContract/TUnitContract.csproj`: the oldest TUnit release with every fix the contract tests cover, now
  1.95.9. It compared with the TUnit version the tests reference, which Renovate moves to the newest release, so a
  package whose minimum had every fix but was not the newest release skipped the contract tests. A reference older than
  the property fails the release build and the script tests, and `tunit-contract.yml` also runs the tests on the
  property's release, so a new test whose fix is newer fails its pull request until the property is raised. No change
  in the package repositories.
- **The API link of the docs site** (`docs/toc.yml`) points to the API page's source, `api/<Package>.yml`, instead of
  the generated `api/<Package>.html`, so docfx checks it and builds without an `InvalidFileLink` warning. The site links
  to the same page. A package repository takes it with `family_sync.py --write`.

## [1.12.0] - 2026-12-18: preview versions, and TUnit contract tests in every release

Minor release. A package repository adopts it through Renovate's update of its pins; nothing else is needed. It has to
be on 1.12.0 before its first preview, and stay there: an older family lint rejects the preview's CHANGELOG heading.

### Added

- **Preview versions** (`0.12.0-preview.1`): the family lint accepts them in CHANGELOG.md, orders them below their
  release, and lets SECURITY.md keep naming the latest release as the supported version. The release workflow already
  published them as prereleases. The dependency minimum gate compares a release with the release before it, not with a
  preview, so its section also names the minimums a preview raised. README, "Preview versions", describes the rules.
- **A release runs the TUnit contract tests** on the minimum TUnit version that the packed adapter declares, before
  anything is published: `package-ci.yml` with `release: true` has a second job for them. A release raises that minimum
  for its consumers; until now a regression in TUnit only stopped the TUnit update of this repository. A minimum older
  than the version the tests are pinned to skips them with a notice. No change in the package repositories.
- **TUnit contract tests for #8111, #8118, #8121 and #8146**, on TUnit 1.95.4, the first release with all of them. They
  pin that a delegate that threw never passes on the default value it left, that a failure keeps the exception as its
  inner exception, in generated assertions too, that a failure message shows a null value and an empty string, and that
  `IsIn` and `IsNotIn` list the items they compared. Each file fails on the last TUnit release without its fix.

## [1.11.0] - 2026-12-16: README samples with nullable on, two rules for assertion chains and tokens

Minor release. A package repository adopts it through Renovate's update of its pins and needs two things: every README
sample compiles without a nullable warning (the samples of all nine packages do), and `family_sync.py --write` for the
new text of CONVENTIONS.md.

### Added

- **TUnit contract tests for #7956, #7958, #7984, #8007, #8015, #8076 and #8080**, on TUnit 1.95.0, the first release
  with all of them. They pin the checks and the `.And`/`.Or` links that survive a mapped value, the modifiers of
  `Matches(...)` and `DoesNotMatch(...)`, inner assertions inside `Assert.Multiple()`, events that a test subscribes to
  from inside itself, and `WaitsFor(...)` on a mapped value. Each file fails on the last TUnit release without its fix.

### Changed

- **README samples compile with nullable reference types on**, as a consumer's code does, and a nullable warning in a
  sample is an error. The compiler turns nullable off in a generated file whatever the project says, so a sample that
  dereferences a possible null passed until now. `#nullable disable` as the first line of a sample turns it off again.
- **CONVENTIONS.md template:** the rule for optional parameters before a `CancellationToken` describes what the packages
  do since JsonAssertions and SseAssertions 0.10.0. A generated assertion keeps the defaults of its full form and gets
  shorter forms with a required token and `[OverloadResolutionPriority(-1)]`, so no call changes its meaning. An
  optional parameter that can hold a token itself, such as `object?`, rules the shorter forms out.
- **CONVENTIONS.md template:** new section "Modifiers return the same assertion". A modifier changes its assertion
  and returns `this`; a new assertion on the same context loses the `.And`/`.Or` link in TUnit. Every package follows
  it already. A package repository takes the section with `family_sync.py --write`.
- **Renovate preset:** the rule that holds `Microsoft.CodeAnalysis` below the central version for Roslyn components
  also covers code-fix projects (`src/*.CodeFixes`) and `Microsoft.CodeAnalysis.CSharp.Workspaces` and
  `Microsoft.CodeAnalysis.Workspaces.Common`. Package repositories read the preset from `main`, so it applies on merge.

## [1.10.0] - 2026-12-08: a gate for dependency minimums

Minor release. Metrics 0.8.0, Math 0.7.0 and Tracing 0.5.0 shipped raised dependency minimums, TUnit 1.90.2 among them
(from Renovate updates), that their CHANGELOGs did not name. A package repository adopts this release through
Renovate's update of its pins; nothing else changes in the repository.

### Added

- **Dependency minimum gate** (`scripts/dependency_minimums.py`, a step of `package-ci.yml`): compares the dependency
  minimums of each packed package with the highest version on nuget.org that is not above it, in each target framework
  that version also has. Each raised minimum needs an entry in the version's CHANGELOG section that names the
  dependency in code formatting and gives the new minimum. For a package version not on nuget.org yet, a missing entry
  fails a release build and a release pull request (a build whose CHANGELOG has a heading for the version), and the
  failure prints the entry to add. Anywhere else, also for a package version already on nuget.org, it is a notice, so
  Renovate's automerge keeps working, and an entry under `[Unreleased]` answers it. A failure to read nuget.org fails a
  release build only.
- **TUnit contract tests for #7805 and #7853.** `Pr7805_AsyncDelegateNullabilityTests.cs` pins that a lambda or
  method group returning `Task<T>`, passed to `Assert.That`, compiles without CS8619 or CS8621;
  `Pr7853_CompletesWithinTests.cs` pins that `CompletesWithin` gives the result of a `Task<T>`, reports a canceled task
  as canceled, and stops its timer. Both fail on TUnit 1.87.12, the last release without the fixes.

### Changed

- **Renovate preset:** no updates of `Microsoft.CodeAnalysis.Common` and `Microsoft.CodeAnalysis.CSharp` in a Roslyn
  component (`src/*.Generator/*.csproj`, `src/*.Analyzers/*.csproj`), which references Roslyn below the central version
  so that the compiler of the oldest supported SDK loads it. An update passed CI, which builds with the newest SDK, and
  would have dropped the component for every older SDK. The central version stays automatic.

## [1.9.0] - 2026-11-23: a Roslyn component targets netstandard2.0

Minor release. The target-framework lint asked every project of a repository for the adapter's frameworks, so a
source generator shipped inside a package (LogAssertions 0.17.0 is the first) failed it: the C# compiler loads a
generator only from `netstandard2.0`. A package repository adopts it by moving its pins and running
`family_sync.py --write` (see the README, "Adopting 1.9.0").

### Changed

- **`family_lint.py`, target frameworks:** a project whose project file sets `<IsRoslynComponent>true</IsRoslynComponent>`
  in a property group directly under `<Project>`, with no Condition on the property or the group, must target
  `netstandard2.0` instead of the adapter's frameworks. As in MSBuild, the last such declaration wins and the name and
  value compare ignoring case. Every other project is checked as before.
- **`CONVENTIONS.md` template:** the target-frameworks rule names the exception for a Roslyn component.

## [1.8.0] - 2026-11-18: the smoke test's NuGet.config is a family template

Minor release. The nine copies of the smoke test's `NuGet.config` told a developer to run "the same pack command
before restore": a pack under the version in the project file, which is a release's. Such a local build stays in the
global packages folder under that version, and another repository's locked restore then fails with NU1403. The
template packs with a new `99.0.0-local` version each time. A package repository adopts it with
`family_sync.py --write` (see the README, "Adopting 1.8.0").

### Added

- **The smoke test's `NuGet.config` is a family template**, at `tests/{{Package}}.TUnit.SmokeTest/NuGet.config`. Its
  comment gives the local commands: pack with `99.0.0-local.<timestamp>`, then run the smoke test with
  `-p:SmokePackageVersion` set to that version. The source mapping is the one the copies had; a repository without a
  core package maps only the adapter.
- **`{{Package}}` in a template's path.** `family_sync.py` fills it in (`render_path`), so a template can live under
  a folder named after the package.
- **XML templates are checked to be well-formed**, with and without a core package. A comment with two hyphens in a
  row (a `--force-evaluate` in the commands, for example) is not valid XML, and NuGet then cannot read the file.

## [1.7.0] - 2026-11-17: TUnit contract tests, every requirements line checked

Minor release. A test per upstream TUnit fix the family contributed now runs on every pull request, so the pull
request of a TUnit release that breaks one of them fails, and the family lint checks every README requirements line. A
package repository adopts it by moving its pins; nothing else changes, and the nine package repositories pass the
new lint check.

### Added

- **TUnit contract tests.** New project `tests/TUnitContract/` with one test file per upstream TUnit fix the family
  contributed or depends on (#5631, #5758, #5796, #5919, #5920, #5921, #5935, #5938, #5940, #7687, #7692, #7788,
  #7793), built with warnings as errors on `net10.0` and `net11.0`. The `TUnit` reference is an exact version (1.86.0,
  the first with #7788 and #7793), so each new TUnit release arrives as a Renovate pull request and the contract shows
  whether a fix has regressed. #5652 is left out: its type is internal and needs an ASP.NET Core test host.
- **`tunit-contract.yml`.** New workflow that builds and runs the contract tests on both frameworks on every pull
  request and push to `main`, so it can be a required check: Renovate then cannot merge a TUnit release that breaks
  the contract.

### Fixed

- **Family lint: every requirements line is checked.** The .NET versions were compared only on a README line with a
  TUnit minimum (`TUnit X.Y.Z or later`), so a core README's `**Requirements:** .NET 9` passed next to `net10.0;net11.0`.
  A line with the `**Requirements:**` label, or one that starts with a plain `Requirements:`, is now checked too. The
  nine package repositories pass it.

## [1.6.0] - 2026-11-16: every .NET line consistent, from the projects to the shipped packages

Minor release. The family targets every .NET version in support (`net10.0;net11.0` today). The README badges, the
copies of the conventions and the Renovate rules drifted from that by hand, and nothing checked the packages that ship.
A repository adopts it with `family_sync.py --write` and the fixes the lint reports (see the README, "Adopting
1.6.0").

### Added

- **Target frameworks in the family lint.** `scripts/family_lint.py` checks that every project under `src/` and
  `tests/` lists the target frameworks of the adapter project, and that the `.NET` shields.io badge and the
  `TUnit X.Y.Z or later` requirements line of every README name exactly those .NET versions; the root and adapter
  READMEs must have both. Over the nine package repositories it reports 14 READMEs whose badge still says `.NET-10.0`
  next to `net10.0;net11.0`, and nothing else.
- **.NET release gate.** New step in `package-ci.yml`, `scripts/net_line_gate.py`: per target framework, a package that
  ships to consumers (the license gate's walk) and ships one version per .NET release must not be newer than the
  framework, so `Microsoft.Extensions.*` 11 in the `net10.0` dependencies fails the build. Such a package is a
  runtime, ASP.NET Core or extensions package by name whose `.nuspec` repository is `dotnet/dotnet` (where those
  packages are built since .NET 10), `dotnet/runtime`, `dotnet/aspnetcore` or `dotnet/extensions`. Build-only packages
  such as SourceLink do not reach consumers and are not checked. The nine package repositories pass it.
- **`CONVENTIONS.md` is a family template.** The copies in the package repositories had three versions of the TFM
  policy section (the Grpc copy named a Math dependency). The template takes the newest one, adds back that a new
  target framework makes a minor release, and states the rules the lint and the gate check.

### Changed

- **Renovate: no major updates for packages that ship one version per .NET release** (`Microsoft.AspNetCore.*`,
  `Microsoft.Bcl.*`, `Microsoft.Extensions.*`, `System.Numerics.Tensors`). They waited for approval in the Dependency
  Dashboard, where approving one would move every target framework to the newest .NET release. A new major belongs to
  a new target framework, added by hand. The SDK and SourceLink keep the approval. The .NET release gate checks every
  runtime package that ships, not only these names.
- `license_gate.py` shares its per-framework walk (`shipped_for`) and its `.nuspec` lookup (`find_nuspec`) with the
  .NET release gate.

### Fixed

- **License gate: every target framework is walked in full.** A package version already walked for one framework was
  not walked again for the next, so a dependency that only a later framework has (the same package version can depend
  on other packages per framework) went unchecked.
- **Dependency snapshot: a restore with a runtime identifier.** When the restore keyed each graph by framework and
  runtime (`net10.0/linux-x64`), `dependency_snapshot.py` read the first graph of the file for every framework, so a
  package that only another framework uses was missing from the dependency submission. Each framework now reads its
  own graph, the way the license gate selects it (`framework_targets`).

## [1.5.0] - 2026-11-14: API comparison without attribute noise, code blocks that must close

Minor release. Two things:
- Package validation no longer records changes of attributes that a consumer never compiles against, so
  `CompatibilitySuppressions.xml` lists only real API differences. A repository adopts it with `family_sync.py --write`
  and one regenerating pack (see the README, "Adopting 1.5.0").
- A code block in a README or docs page that no fence closes now fails the README samples step or the docs link
  check. Before, the rest of the page silently rendered as code.

### Added

- **Excluded attributes for package validation.** New template `.config/apicompat-excluded-attributes.txt`, which the
  `Directory.Build.targets` template passes to package validation (`ApiCompatExcludeAttributesFile`):
  `GenerateAssertionAttribute` (its expectation message) and the compiler's async, iterator and async-iterator state
  machine attributes (their argument names a generated class whose number shifts when a method is added). Their
  changes were recorded as `CP0015` entries: 27 in SseAssertions.TUnit, 25 in MetricsAssertions.TUnit. A pack of
  SseAssertions.TUnit with the template drops all 27 and keeps the 21 entries of real API additions.
- **Unclosed code blocks in the docs.** `scripts/docs_linkcheck.py` reports a fenced code block that no fence closes,
  with its line. The rest of the page, or of the list item or block quote that ends it, would render as code, and its
  links went unchecked.

### Fixed

- **README samples: a fence line with text after it no longer closes a block.** `scripts/readme_samples.py` closed a
  block at any line that starts with the fence, such as "\`\`\` More text.". In CommonMark only the fence characters
  close a block, so on GitHub and nuget.org the rest of the README rendered as code while the sample still compiled
  (MetricsAssertions.TUnit, found in review). Such a block, and any block that no fence closes (also one that its list
  item or block quote ends, leaving the rest of that container as code), now fails the step with the README line, with
  `readme-samples: report` as well as `enforce` (the script exits with 3 for it, and `package-ci.yml` fails on 3 in both
  modes).
- **Fenced code blocks found as CommonMark finds them.** `scripts/readme_samples.py` and `scripts/docs_linkcheck.py` now
  share `scripts/markdown_fences.py`. A fence opens or closes a block when it is indented at most three spaces from the
  content of its container: the page, a list item or a block quote. Before, `readme_samples.py` took a fence at any
  indentation (also a line of an indented code block) and closed a block at a fence indented any amount, and a fence
  after `>` was not found. A line that starts with inline code, such as "\`\`\`x\`\`\` text", opens no block, and a
  block ends with its list item or block quote. The scanner follows what decides where a fence can be: an ordered list
  item that does not start at 1, or an empty item (nothing after the marker but spaces), cannot interrupt a paragraph,
  and an empty item ends at a blank line; a block quote ends at a line without its `>`, unless the line continues a
  paragraph; a setext heading underline ends a paragraph; an indented code line is not paragraph text that a later line
  continues; and the lines of an HTML block (a comment, a `<pre>` element, a block tag such as `<details>` up to the
  blank line that ends it) are raw HTML, so a fence there is not a fence. Where the CommonMark reference implementations
  differ, the scanner follows cmark, which GitHub renders Markdown with. Whitespace is spaces and tabs only, so a
  no-break space after a fence keeps it from closing a block and a line with one is not blank; lines end only at a line
  feed or carriage return (not at a form feed or a Unicode line separator), and both scripts drop a byte order mark,
  which before hid a fence on the first line of a docs page. A sample inside a block quote is not compiled, as before: a
  quote is an aside, such as an example of a mistake. A scan of the 80 Markdown files of the nine package repositories
  finds no block that fails the new rules, every README gives the same samples as before, and the docs pages check the
  same links.
- **Docs links: code found as CommonMark finds it.** `scripts/docs_linkcheck.py` took an indented line for code only
  after a blank line and outside lists, so a dead link in a list item's indented code failed the check; it paired
  backticks across any lines up to a blank line, so a stray backtick could pair with one in a heading or list item below
  it and hide every link in between; and a backslash-escaped backtick opened inline code. It now leaves out what
  `markdown_fences.scan` reports as code or HTML (fenced and indented code, also in list items and block quotes, and
  HTML blocks such as a commented-out link), pairs inline code within one paragraph and drops HTML comments there. An
  indented line in a footnote stays checked, as footnotes are not followed and the line may continue the note.

## [1.4.0] - 2026-11-13: a test run per target framework, shared support workflows, family templates, package checks

Minor release. Three things:
- A repository can target several .NET versions, for example `net10.0;net11.0`: every test suite, the smoke test and
  the Native AOT gate run once per target framework, read from each project. A single-framework repository runs
  exactly as before.
- What every package repository kept its own copy of now lives here once: the support workflows (lint, docs, CodeQL,
  zizmor), their scripts, the Renovate configuration, and the shared files as templates with a check. Nothing changes
  for a repository until it moves its pin and runs `family_sync.py --write` (see the README, "Adopting 1.4.0").
- New checks of what a consumer gets: NuGet package validation, the packed XML documentation, and the README code
  samples compiled against the packed packages (reported, not yet enforced, until a repository opts in).

### Added

- **Target frameworks** step in `package-ci.yml`. It reads `TargetFrameworks` (or `TargetFramework`) of the core,
  adapter, snapshot and smoke test projects with `dotnet msbuild -getProperty`, so adding a framework to a
  repository needs no workflow change. A test project that targets anything other than `netX.Y` fails the build.
- **Runtimes for every target framework.** The `global.json` SDK brings only its own runtime, so a second
  `actions/setup-dotnet` step installs the SDK of each other .NET version the projects target. `global.json` keeps
  selecting the pinned SDK. The step is skipped when all frameworks match the pinned SDK.
- **Reusable support workflows:** `package-lint.yml`, `package-docs.yml`, `package-codeql.yml` (with the shared
  `codeql/package-config.yml`) and `package-zizmor.yml`. They were identical in all nine package repositories; each
  repository now keeps a thin caller. CodeQL now builds only the shipped projects (`src/*/*.csproj`): for C#, it
  analyzes what the build compiles, so the repositories' `paths-ignore` of `tests/**` never applied. The docs
  workflow also rewrites links to `README.md` to the site's `index.md`. `dependency-review.yml` (a required check) and `scorecard.yml` (Scorecard's
  publishing rules) stay in the repositories.
- **Shared scripts:** `scripts/family_lint.py` and `scripts/docs_linkcheck.py`, moved here from the repositories'
  copies, with their tests. `family_lint.py` now also flags known British spellings in the tracked text files (a word
  list: the spellings the family used before, the common -ise verbs and analyse; code such as `IsCancelled` passes)
  and three README facts: the TUnit minimum in every README equals the central TUnit version, the adapter README
  names every sibling package, and the first `SECURITY.md` supported-versions row is the current version line.
  `docs_linkcheck.py` now skips links shown as code (fenced and inline code, and indented code outside lists and
  footnotes) and reads angle-bracket link destinations as Markdown does.
- **Renovate preset** `renovate/family.json`: the shared configuration of the package repositories. TUnit version
  literals now also move in every README (the core READMEs were missed before), and a major update of a package of the
  .NET release line waits for approval in the Dependency Dashboard instead of opening a pull request that would move
  every target framework's entry.
- **Family templates** `templates/package/` and `scripts/family_sync.py`: the files every repository shares, with
  placeholders for the package name, the documentation domain, the assertions-ci pin and core-only lines. The check
  (also run by `package-lint.yml`) reports missing, differing and obsolete files and missing local tools; `--write`
  updates a repository and keeps its own pins of other actions, then lists the missing local tools it cannot add.
  The workflow callers are stored as `.yml.template`, and `docs/docfx.json` as `docfx.json.template` (its
  core-only line is not valid JSON). The templates fix drift found across the repositories: the `.gitattributes` snapshot rules and spelling, the
  `.gitignore` entries, the unreachable `return true;` in `Directory.Build.targets` (CS0162 at pack), and docfx
  reading `filterConfig.yml` as a page. The `Directory.Build.props` template sets `LangVersion` 15.0 (C# 15, from
  the .NET 11 SDK the family builds with to target `net10.0` and `net11.0`).
- **NuGet package validation** in `package-ci.yml`: Meziantou's validator checks every packed package for SourceLink
  and a deterministic build, symbols whose sources resolve, XML documentation, readme, license, repository metadata,
  tags and optimized assemblies; an icon is required from version 1.0.0. `scripts/nuget_validation_report.py` turns
  its output into one annotation per rule. The published packages of all nine repositories pass apart from the icon.
- **XML documentation check** in `package-ci.yml` (`scripts/xmldoc_check.py`): no empty member, no generator
  placeholder summary (`Generated extension method for ...`), and every `<inheritdoc cref>` leads to a summary. The
  packages built on TUnit 1.81.10 or later pass; the earlier ones carry placeholders that a rebuild removes.
- **README code samples** in `package-ci.yml` (`scripts/readme_samples.py`, input `readme-samples`): every C# sample
  of the READMEs compiles against the packed packages in a consumer-style project, with `#line` mapping each error to
  its README line. `report` (the default) shows failures as warnings, `enforce` fails the build. The README describes
  the sample conventions, `no-compile` and the optional `tests/ReadmeSamples.Prelude.cs`.
- **Coverage per test run:** before the merge, the job summary shows each suite's coverage per framework and
  assembly (`scripts/coverage_table.py`); report only.
- **typos** in `package-lint.yml`, with the family dictionary `typos/family.toml` (generated files excluded, the
  family's correct words listed). It finds no typos in the nine repositories today. A repository that allows only
  selected actions must add `crate-ci/typos@*` to them (README, "Adopting 1.4.0").

### Changed

- The core, adapter and snapshot suites run with `--framework` for each target framework. Each run writes its
  coverage report to its own output folder, and the merge step merges them all; the thresholds apply to the
  merged report, as before.
- The smoke test runs on each target framework, and the Native AOT gate publishes and runs one native executable
  per target framework.
- A suite, smoke test or Native AOT gate that fails on one framework still runs on the others; the step then fails
  with one error that names the frameworks that failed.
- The build job's timeout is 30 minutes instead of 20, since a two-framework repository runs every suite twice.
- This repository's Renovate configuration extends the family preset, as every package repository does, and keeps
  the action pins in the workflow templates and the pinned tool versions current.
- This repository's own checks: actionlint and zizmor also check the workflow templates, rendered for a demo package
  (`scripts/render_templates.py`); `renovate-config.yml` validates the preset, the repository template and this
  configuration with Renovate's validator, all three as repository configuration; `spelling.yml` runs typos with the family dictionary; `scripts.yml` measures
  the script tests and fails below 90% line and branch coverage. Every script is at 100%.
- The template `.gitignore` ignores `tests/.readme-samples/`, the generated sample project.

## [1.3.0] - 2026-11-02: API compatibility suppression check

Minor release. A repository whose packed API differs from its ApiCompat baseline in a way its committed
`CompatibilitySuppressions.xml` does not record now fails CI: run
`dotnet pack -p:ApiCompatGenerateSuppressionFile=true` locally and commit the regenerated file.

### Added

- **API compatibility suppression check** in `package-ci.yml`. Pack regenerated `CompatibilitySuppressions.xml`
  instead of failing on an API difference, so ApiCompat never blocked on its own. Both packs now pass
  `ApiCompatGenerateSuppressionFile=true`, and the build fails when pack changes a committed suppression file or
  adds one, including one that a `.gitignore` pattern would hide; the fix is to run
  `dotnet pack -p:ApiCompatGenerateSuppressionFile=true` locally and commit the regenerated file, which puts the
  API change into the pull request.

### Changed

- `package-ci.yml` merges the coverage reports in `$RUNNER_TEMP` instead of `./coverage-merged`, so a local run of
  the same steps leaves no untracked folder in the repository.

## [1.2.1] - 2026-11-01: release notes attached to the GitHub release

Patch release. Callers need no change.

### Fixed

- `package-publish` attaches `RELEASE_NOTES.md` to the GitHub release. `SHA256SUMS` lists it, so without it
  `sha256sum --check SHA256SUMS` on the downloaded assets failed on a missing file (first seen on
  SnapshotAssertions v0.8.0; `--ignore-missing` checks those assets).

## [1.2.0] - 2026-10-31: dependency graph and provenance bundles

Minor release. Callers of `package-ci.yml` and `package-publish` need no change; `dependency-graph.yml` is opt-in
through one job in the repository's `ci.yml`.

### Added

- **`dependency-graph.yml`**, a reusable workflow that submits the resolved NuGet dependencies to GitHub's
  dependency graph. A read-only job restores in locked mode and builds the snapshot from `project.assets.json`;
  a separate job with `contents: write`, which runs no project code, submits it. The snapshot lists every package
  with its exact version, direct or indirect, and runtime or development scope. Dependabot alerts then match the
  real versions.
- **Provenance bundle on GitHub releases.** `package-publish` attaches the Sigstore bundle of the provenance
  attestation as `<Package>.<version>.intoto.jsonl`, so a package can also be verified offline
  (`gh attestation verify --bundle`).

### Changed

- `package-ci.yml` restores with `--locked-mode`. The repositories already enable locked mode on GitHub Actions;
  the flag makes it explicit where the restore runs.

## [1.1.0] - 2026-10-31: release builds and the publish action

Minor release: the release path for the package repositories. Callers of `package-ci.yml` need no change; a
new, non-required `Upload coverage` check appears next to `Build, test & pack`.

### Added

- **Release builds in `package-ci.yml`** (`release: true`). Every CI gate runs on the exact packages that ship, and
  the job adds:
  - a version gate (the tag must match the csproj versions);
  - release notes from the CHANGELOG;
  - a CycloneDX SBOM (build-time packages listed with scope `excluded`) and an OpenVEX document per package;
  - a `SHA256SUMS` file.

  All of it is uploaded as the `release-packages` artifact. A run without a tag is a dry-run.
- **`package-publish`**, a composite action for the publish job of a package repository's `release.yml`. It runs
  no project code:
  - checks that the tag is signed, annotated, unmoved and on the default branch;
  - checks every release file against the build job's checksums;
  - attests provenance (`actions/attest`) and SBOMs;
  - pushes to NuGet through Trusted Publishing;
  - creates the GitHub release with `gh`.
- **Release workflow** for this repository: a signed `vX.Y.Z` tag creates the GitHub release from the CHANGELOG.

### Changed

- The Codecov upload moved from the build job to its own `Upload coverage` job, the only job with an OIDC token,
  so build and test code no longer runs next to a credential. The caller's `ci.yml` doesn't change.

## [1.0.0] - 2026-10-31: reusable package CI workflow

First release. The SseAssertions repository ran it as a pilot before release, including the Native AOT gate on
Linux and the Codecov OIDC upload.

### Added

- **`package-ci.yml`**, a reusable workflow that builds, tests and packs one package repository by convention
  (inputs `package` and `has-core`). Tests run with coverage; the reports are merged, uploaded to Codecov through
  OIDC, and gated at 90% line and branch coverage by default.
- **License gate** (`scripts/license_gate.py`): every package that ships to consumers must be MIT or be listed in
  the `license-allowlist` input.
- **Package-content check** (`expected-package-files` input) for files such as `build/*.targets` that unit tests
  cannot see.
- **Smoke test against the exact packed version** of the adapter, passed as `SmokePackageVersion`.
- **Native AOT gate** that publishes the smoke consumer with `PublishAot` in both restore and publish, verifies a
  native executable was produced, and runs it.
- **actionlint** and **script test** workflows; zizmor and CodeQL now run on every change, so all four can be
  required status checks.

[unreleased]: https://github.com/JohnVerheij/assertions-ci/compare/v2.1.0...HEAD
[2.1.0]: https://github.com/JohnVerheij/assertions-ci/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.15.0...v2.0.0
[1.15.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.14.0...v1.15.0
[1.14.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.13.0...v1.14.0
[1.13.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.12.0...v1.13.0
[1.12.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.11.0...v1.12.0
[1.11.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.10.0...v1.11.0
[1.10.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.9.0...v1.10.0
[1.9.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.8.0...v1.9.0
[1.8.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/JohnVerheij/assertions-ci/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/JohnVerheij/assertions-ci/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/JohnVerheij/assertions-ci/releases/tag/v1.0.0
