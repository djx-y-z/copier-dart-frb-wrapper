# copier-dart-frb-wrapper - Claude Code Configuration

## Overview

This is a Copier template for generating Dart/Flutter packages that wrap native Rust libraries using Flutter Rust Bridge (FRB) with full CI/CD support.

## Claude Skills

This project includes Claude Skills to help with common tasks:

| Skill | Description |
|-------|-------------|
| `create-project` | Generate new project from template (local or GitHub) |
| `test-template` | Test template with different configurations |
| `add-variable` | Add new variables to copier.yml |
| `jinja-syntax` | Jinja2 syntax reference |
| `release-template` | Create new template releases |

## Project Structure

```
copier-dart-frb-wrapper/
├── copier.yml              # Template configuration and variables
├── README.md               # Template documentation
├── CONTRIBUTING.md         # Contribution guidelines
├── CHANGELOG.md            # Version history
├── CLAUDE.md               # This file
├── LICENSE                 # MIT license
├── .claude/skills/         # Claude Code skills for this project
├── macros/                 # Shared Jinja macros — imported by templates, never copied
└── template/
    └── {{ package_name }}/ # Template directory (Jinja2 syntax)
        ├── lib/            # Dart library code
        ├── rust/           # Rust crate with FRB
        ├── scripts/        # Utility scripts
        ├── hook/           # Build hook for native library download
        ├── .github/        # GitHub Actions workflows
        ├── .claude/skills/ # Claude Code skills for generated project
        └── ...
```

## Template Variables

### Required

| Variable | Type | Description |
|----------|------|-------------|
| `package_name` | string | Dart package name (lowercase, underscores) |
| `description` | string | Package description |
| `native_library_name` | string | Name of native library |
| `github_repo` | string | GitHub repository of wrapper package |
| `native_repo` | string | GitHub repository of native library |

### Optional

| Variable | Type | Default | Description |
|----------|------|---------|-------------|
| `crate_name` | string | `<package_name>_frb` | Rust crate name |
| `rust_edition` | string | `2024` | Rust edition (2021 or 2024) |
| `rust_version` | string | `1.88` | Minimum Rust version (MSRV) |
| `frb_version` | string | `2.13.0` | Flutter Rust Bridge version |
| `forbidden_features` | string | `` | Cargo features banned from the shipped graph, `crate=feat1,feat2;crate2=feat3`; empty renders no gate |
| `enable_web` | boolean | `true` | Enable Web/WASM support |
| `enable_freezed` | boolean | `true` | Add freezed (only data-carrying enums or structs need it) |
| `enable_protoc` | boolean | `false` | Enable Protocol Buffers support (install protoc in setup/CI) |
| `enable_fuzzing` | boolean | `true` | Include a cargo-fuzz harness (rust/fuzz/, Fuzz CI, Makefile targets) |
| `enable_integration_tests` | boolean | `false` | The package inside the example app on every platform, in CI too: `*-example` targets, `integration.yml`, coverage and release gates; the tests are the project's |
| `enable_claude` | boolean | `true` | Include Claude Code files |
| `upstream_crates` | string | `` | Upstream Rust crates (comma-separated); the first is the primary one |
| `upstream_source` | enum | `git_tag` | Where they come from: `git_tag` (a tag of `native_repo`) or `crates_io` (the registry) |
| `upstream_version` | string | `` | The pin: the tag with `git_tag`, the primary crate's exact version with `crates_io` |
| `version_tag_prefix` | string | `v` | Tag prefix for version normalization (`git_tag` only) |
| `upstream_crate_versions` | string | `` | `crates_io` with several crates: `crate=X.Y.Z,...`, the requirement on each crate after the first |
| `enable_upstream_advisories` | boolean | `true` | Daily check of `native_repo`'s security advisories against the locked upstream crates (with `upstream_crates` only) |
| `flutter_version` | string | `3.38.4` | Flutter version for FVM |
| `dart_sdk_version` | string | `^3.10.0` | Dart SDK version constraint |
| `flutter_sdk_version` | string | `>=3.38.0` | Flutter SDK version constraint |
| `ios_min_version` | string | `13.0` | iOS minimum deployment target |
| `macos_min_version` | string | `10.15` | macOS minimum deployment target |
| `linux_min_glibc` | string | `` | Newest glibc the released Linux libraries may need; empty prints it and refuses nothing |
| `android_min_sdk` | string | `24` | Android minimum SDK |
| `android_compile_sdk` | string | `36` | Android compile SDK |
| `android_ndk_version` | string | `28.2.13676358` | Android NDK version for Rust (r28+: Clang 17 cannot assemble OpenSSL 3.6) |
| `android_gradle_version` | string | `8.11.1` | Android Gradle plugin version |
| `android_java_version` | enum | `17` | Java version for Android compilation (11/17/21) |
| `license` | enum | `MIT` | Package license |
| `copyright_year` | string | `2026` | Year of first publication for the LICENSE copyright line |
| `topics` | string | `ffi,native,rust` | pub.dev topics (comma-separated) |

## Template Syntax

This template uses Jinja2 with [jinja2-strcase](https://pypi.org/project/jinja2-strcase/) extension:

```jinja2
{{ package_name }}                    # Variable substitution
{{ package_name | to_camel }}         # PascalCase: MyPackage
{{ package_name | to_lower_camel }}   # camelCase: myPackage
{{ package_name | to_snake }}         # snake_case: my_package
{{ package_name | to_screaming_snake }} # CONSTANT_CASE: MY_PACKAGE
{% if enable_web %}...{% endif %}     # Conditional for web support
{% if upstream_crates %}...{% endif %} # Conditional for upstream crates
```

## Testing the Template

**Always pass `--vcs-ref HEAD` when testing local changes** — without it,
Copier renders the template from the latest git *tag*, silently ignoring
uncommitted (and even committed-but-untagged) changes.

### Basic FRB project (web enabled by default)
```bash
copier copy . /tmp/test_frb \
  --trust \
  --defaults \
  --vcs-ref HEAD \
  --data package_name=test_frb \
  --data description="Test FRB wrapper" \
  --data native_library_name=testlib \
  --data github_repo=user/test_frb \
  --data native_repo=original/testlib
```

### Without Web/WASM support
```bash
copier copy . /tmp/test_no_web \
  --trust \
  --defaults \
  --vcs-ref HEAD \
  --data package_name=test_no_web \
  --data description="Test without web" \
  --data native_library_name=testlib \
  --data github_repo=user/test_no_web \
  --data native_repo=original/testlib \
  --data enable_web=false
```

### With upstream crate
```bash
copier copy . /tmp/test_upstream \
  --trust \
  --defaults \
  --vcs-ref HEAD \
  --data package_name=test_upstream \
  --data description="Test upstream wrapper" \
  --data native_library_name=signal \
  --data github_repo=user/test_upstream \
  --data native_repo=signalapp/libsignal \
  --data upstream_crates=libsignal \
  --data upstream_version=v0.86.0
```

### With upstream crates from crates.io
```bash
copier copy . /tmp/test_crates_io \
  --trust \
  --defaults \
  --vcs-ref HEAD \
  --data package_name=test_crates_io \
  --data description="Test crates.io wrapper" \
  --data native_library_name=upstream \
  --data github_repo=user/test_crates_io \
  --data native_repo=owner/upstream \
  --data upstream_crates=upstream-core,upstream-protocol \
  --data upstream_source=crates_io \
  --data upstream_version=1.2.3 \
  --data upstream_crate_versions=upstream-protocol=0.6.0
```

## Upstream Sources

`upstream_source` says where the upstream crates come from, and nothing else in
the template asks the answer directly. Everything that depends on it, prose
aside, lives in two places:

- `macros/upstream.jinja` — what the rendered files need: the dependency line
  in `rust/Cargo.toml`, the README badge version, the link to an upstream
  release, the `allow-git` entry in `rust/deny.toml`, the wording of the update
  workflow. Imported with `{% import "macros/upstream.jinja" as upstream with
  context %}`; copier resolves imports from this repository's root, and nothing
  outside `template/` is copied, so the file reaches no generated project.
- `template/scripts/src/upstream_source.dart.jinja` — what the scripts need,
  behind one interface: how a pin is read from and written to `rust/Cargo.toml`,
  validated, compared, looked up upstream, and mapped to a commit for the
  CHANGELOG generator. **Every source is compiled into every generated
  project**; only the constants at the bottom of the file are rendered from the
  answers. This repository's CI renders projects but compiles them only in
  `rendered-scripts`, so Dart that Jinja emitted for one source alone would be
  compiled by no project using another.

Adding a source is therefore: a new value in `copier.yml` (values are
permanent — an answers file keeps them for as long as the project lives, so
add, never rename), a class in `upstream_source.dart.jinja` with its tests in
`template/test/scripts/upstream_source_test.dart.jinja`, a branch in each macro
of `macros/upstream.jinja`, a validator branch for `upstream_version`, and a
row in the `rendered-scripts` matrix of `.github/workflows/test.yml`.

Prose is the exception. A sentence that reads differently per source compares
`upstream.source()` where it stands — in `template/CLAUDE.md.jinja`, the update
skill, `template/.github/dependabot.yml.jinja` and the update workflow
(`grep -rln "upstream.source()" template`) — with the `git_tag` wording in its
`else`, so a new source reads as `git_tag` there until each one is looked at.
⚠ In an indented file such as YAML, open those branches with `{%- if … %}` at
the start of a line, never `{% if … -%}`: `-%}` strips the next line's
indentation along with the newline.

A generated project switches source only by hand — `copier update -d
upstream_source=<value> -d upstream_version=<pin> ...` — because the update
bot runs `copier update --defaults` and passes no answers.

## Files with Conditional Content

These files have conditional blocks based on `enable_web` or `upstream_crates`:

- `rust/Cargo.toml.jinja` - upstream crate dependencies, web features
- `rust/.cargo/config.toml.jinja` - WASM configuration
- `pubspec.yaml.jinja` - web platform
- `Makefile.jinja` - build-web, setup-web targets
- `.github/workflows/build-{{ package_name }}.yml.jinja` - WASM build job
- `hook/build.dart.jinja` - WASM download support
- `README.md.jinja` - web platform mention
- `CLAUDE.md.jinja` - web commands
- `.pubignore.jinja` - downloaded WASM output
- `scripts/README.md.jinja` - `make build-web` in the local-build list
- `.claude/skills/frb-patterns/SKILL.md.jinja` - Web/WASM Considerations section

## Versioning

Copier uses **git tags** for template versioning:

```bash
# Create a new version
git tag v1.0.0
git push origin v1.0.0

# Users can specify version
copier copy https://github.com/djx-y-z/copier-dart-frb-wrapper project --vcs-ref v1.0.0

# Update existing project to new version
cd project && copier update
```

**Important:**
- Without tags, Copier uses HEAD (shows "No git tags found" warning)
- Use semantic versioning: v1.0.0, v1.1.0, v2.0.0
- `copier update` detects new versions from tags

## Copier Configuration

Key settings in `copier.yml`:

- `_min_copier_version: "9.3.1"` - Minimum Copier version
- `_subdirectory: template` - Template files location
- `_templates_suffix: .jinja` - Only process `.jinja` files
- `_jinja_extensions` - Case conversion filters (jinja2-strcase)
- `_tasks` - Post-generation commands (create example apps)
- `_exclude` - Files to exclude from generation

## Development

### Requirements

```bash
pip install copier jinja2-strcase
# or
brew install copier && pip install jinja2-strcase
```

### Quick Test

```bash
# Test with defaults
copier copy . /tmp/test --trust --defaults --vcs-ref HEAD \
  --data package_name=test \
  --data description=Test \
  --data native_library_name=lib \
  --data github_repo=u/r \
  --data native_repo=o/lib

# Check generated files
ls -la /tmp/test/test/
```

### Updating the Template

1. Edit files in `template/{{ package_name }}/`
2. Use `.jinja` suffix for files with Jinja2 content
3. Test with different variable combinations (`enable_web`, `upstream_crates`)
4. Update `copier.yml` if adding new variables
5. Update documentation (README.md, CLAUDE.md, CONTRIBUTING.md)
6. Add changes to CHANGELOG.md under `[Unreleased]`
