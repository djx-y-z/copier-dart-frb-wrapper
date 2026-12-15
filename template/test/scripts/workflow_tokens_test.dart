import 'dart:io';

import 'package:test/test.dart';
import 'package:yaml/yaml.dart';

import '../../scripts/src/common.dart';

/// The make targets whose scripts call the GitHub API.
///
/// The scripts' own helpers (`githubApiGet`, `githubApiFetch`, the upstream
/// source's `upstreamHttp`) send `GITHUB_TOKEN` or `GH_TOKEN` when one is set
/// and otherwise go anonymous — 60 requests an hour per runner address, shared
/// with every other job on it — without failing: a refused call leaves out what
/// it would have read, a refused compare an update entry's whole range. So a
/// step that forgets the token degrades quietly rather than fails, which is how
/// the update entry's step ran without one. `fetch-web` and
/// `verify-web-release` call `gh`, which needs one of the two as well.
///
/// Add a target here when its script starts calling GitHub.
final githubTargets = RegExp(
  r'\bmake\s+(check-new-[A-Za-z0-9_]+-version|check-upstream-advisories|'
  'check-exists-[A-Za-z0-9_]+-frb-release|check-template-updates|'
  'update-template|update-evidence|update-changelog|fetch-web|'
  r'verify-web-release)(?![\w-])',
);

/// Every step of [workflow] whose `run:` names one of [githubTargets], as
/// `job / step` with whether a token reaches it.
///
/// A token reaches a step from the workflow's `env:`, its job's or its own: a
/// key `GITHUB_TOKEN` or `GH_TOKEN` with a value that is not empty. Anything
/// this cannot read — a step that is not a map, an `env:` that is an
/// expression rather than a map — counts as no token: the test fails on what
/// it cannot read rather than passing it.
List<({String step, bool token})> githubSteps(String workflow) {
  final doc = loadYaml(workflow);
  if (doc is! Map) return const [];
  bool carries(Object? env) =>
      env is Map &&
      ['GITHUB_TOKEN', 'GH_TOKEN'].any((key) {
        final value = env[key];
        return value != null && '$value'.trim().isNotEmpty;
      });
  final steps = <({String step, bool token})>[];
  final jobs = doc['jobs'];
  if (jobs is! Map) return const [];
  for (final MapEntry(key: jobName, value: job) in jobs.entries) {
    if (job is! Map) continue;
    final list = job['steps'];
    if (list is! List) continue;
    for (final (index, step) in list.indexed) {
      final run = step is Map ? step['run'] : null;
      if (run is! String || !githubTargets.hasMatch(run)) continue;
      final name = (step as Map)['name'] ?? 'step ${index + 1}';
      steps.add((
        step: '$jobName / $name',
        token:
            carries(doc['env']) || carries(job['env']) || carries(step['env']),
      ));
    }
  }
  return steps;
}

void main() {
  group('githubSteps', () {
    String workflow({String top = '', String job = '', String step = ''}) =>
        '''
$top
jobs:
  update:
    runs-on: ubuntu-latest
$job
    steps:
      - name: Write the entry
$step
        run: make update-changelog ARGS="--ci"
      - name: Something else
        run: make test
''';

    test('finds the step, and the token in its own env', () {
      expect(
        githubSteps(
          workflow(
            step: r'''
        env:
          GITHUB_TOKEN: ${{ github.token }}''',
          ),
        ),
        [(step: 'update / Write the entry', token: true)],
      );
    });

    test("takes the job's env and the workflow's, and GH_TOKEN", () {
      expect(
        githubSteps(
          workflow(
            job: r'''
    env:
      GH_TOKEN: ${{ github.token }}''',
          ),
        ).single.token,
        isTrue,
      );
      expect(
        githubSteps(
          workflow(
            top: r'''
env:
  GITHUB_TOKEN: ${{ github.token }}''',
          ),
        ).single.token,
        isTrue,
      );
    });

    test('a step with other keys only has no token', () {
      expect(
        githubSteps(
          workflow(
            step: r'''
        env:
          AI_MODELS: ${{ vars.AI_MODELS }}''',
          ),
        ).single.token,
        isFalse,
      );
    });

    test('an empty value, or an env it cannot read, is no token', () {
      expect(
        githubSteps(
          workflow(
            step: '''
        env:
          GITHUB_TOKEN: ""''',
          ),
        ).single.token,
        isFalse,
      );
      expect(
        githubSteps(
          workflow(
            step: r'''
        env: ${{ fromJSON(inputs.env) }}''',
          ),
        ).single.token,
        isFalse,
      );
    });

    test('names each target, and no other', () {
      for (final run in [
        'make check-new-upstream-version ARGS="--ci"',
        'make check-upstream-advisories',
        'make check-exists-pkg-frb-release ARGS="--ci"',
        'make check-template-updates',
        'make update-template ARGS="--version v1.2.3"',
        'make update-evidence ARGS="--out x"',
        'if make update-changelog ARGS="--ci"; then',
        r'${{ matrix.prefix }} make fetch-web',
        'make verify-web-release ARGS=--current',
      ]) {
        expect(githubTargets.hasMatch(run), isTrue, reason: run);
      }
      for (final run in [
        'make test',
        'make check-web',
        'make verify-web',
        'make update-changelog-notes',
        'make check-template-updates-later',
      ]) {
        expect(githubTargets.hasMatch(run), isFalse, reason: run);
      }
    });
  });

  test('every step of this project that calls GitHub carries a token', () {
    final workflows = Directory('${getPackageDir().path}/.github/workflows');
    final steps = [
      for (final file in workflows.listSync().whereType<File>())
        if (RegExp(r'\.ya?ml$').hasMatch(file.path))
          for (final step in githubSteps(file.readAsStringSync()))
            (file: file.uri.pathSegments.last, step: step),
    ];
    // The update entry's step is in every project, so a pattern that stopped
    // matching it would pass everything else by finding nothing.
    expect(
      steps.map((s) => s.step.step),
      contains(endsWith('/ Update CHANGELOG.md')),
    );
    expect(
      [
        for (final s in steps)
          if (!s.step.token) '${s.file}: ${s.step.step}',
      ],
      isEmpty,
      reason: 'these steps call the GitHub API without a token',
    );
  });
}
