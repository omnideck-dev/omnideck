import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const read = (path) => readFile(new URL(path, import.meta.url), 'utf8');
const releaseNoteWorkflow = await read('../.github/workflows/release-note-policy.yml');
const desktopWorkflow = await read('../.github/workflows/desktop.yml');
const publishWorkflow = await read('../.github/workflows/publish.yml');
const aptInstaller = await read('../.github/scripts/install-apt-packages.sh');

test('release-note metadata events cancel stale checks for the same pull request', () => {
  assert.match(
    releaseNoteWorkflow,
    /group: release-note-policy-\$\{\{ github\.event\.pull_request\.number \|\| github\.ref \}\}/,
  );
  assert.match(
    releaseNoteWorkflow,
    /cancel-in-progress: \$\{\{ github\.event_name == 'pull_request' \}\}/,
  );
});

test('app notes do not start the native desktop package matrix', () => {
  assert.equal(
    [...desktopWorkflow.matchAll(/- "docs\/releases\/v\*\.md"/g)].length,
    2,
  );
  assert.doesNotMatch(desktopWorkflow, /docs\/releases\/\*\*/);
});

test('Desktop package builds are gated by deterministic change classification', () => {
  assert.equal(
    [...desktopWorkflow.matchAll(/- "\.github\/scripts\/desktop-build-matrix\.mjs"/g)]
      .length,
    2,
  );
  assert.match(desktopWorkflow, /test:\n    needs: changes/);
  assert.match(
    desktopWorkflow,
    /runtime_image:\n    needs: \[changes, test\]\n    if: needs\.changes\.outputs\.build_required == 'true'/,
  );
  assert.match(
    desktopWorkflow,
    /build:\n    needs: \[changes, runtime_image\]\n    if: needs\.changes\.outputs\.build_required == 'true'/,
  );
  assert.match(
    desktopWorkflow,
    /matrix: \$\{\{ fromJSON\(needs\.changes\.outputs\.matrix\) \}\}/,
  );
  assert.match(
    desktopWorkflow,
    /artifact_contract:\n    needs: \[changes, build, build_macos_release\][\s\S]*?needs\.changes\.outputs\.full_matrix == 'true'/,
  );
  assert.equal(
    [...desktopWorkflow.matchAll(/if: needs\.changes\.outputs\.native_tests_required == 'true'/g)]
      .length,
    5,
  );
});

test('browser jobs reuse hosted Chrome instead of downloading Playwright browsers', () => {
  assert.doesNotMatch(publishWorkflow, /playwright install/);
  assert.equal(
    [...publishWorkflow.matchAll(/runs-on: ubuntu-24\.04/g)].length >= 2,
    true,
  );
  assert.match(publishWorkflow, /google-chrome --version/);
  assert.match(
    publishWorkflow,
    /just e2e tests\/e2e\/ --browser-channel chrome/,
  );
});

test('pre-merge jobs are named for their verification responsibilities', () => {
  assert.match(
    publishWorkflow,
    /python-unit-tests:\n    name: Python unit tests/,
  );
  assert.match(
    publishWorkflow,
    /integration-tests:\n    name: Python and browser integration tests/,
  );
  assert.match(
    publishWorkflow,
    /frontend-tests:\n    name: Frontend unit tests/,
  );
  assert.match(
    publishWorkflow,
    /static-analysis:\n    name: Static analysis and repository policy/,
  );
  assert.match(
    publishWorkflow,
    /build:\n    needs: \[python-unit-tests, integration-tests, frontend-tests, static-analysis\]/,
  );
});

test('pull requests run e2e on a local image that is never published', () => {
  const pullRequestE2eJob = publishWorkflow.slice(
    publishWorkflow.indexOf('  pull-request-e2e-tests:'),
    publishWorkflow.indexOf('  e2e-tests:'),
  );

  assert.match(pullRequestE2eJob, /name: End-to-end tests/);
  assert.match(
    pullRequestE2eJob,
    /if: github\.event_name == 'pull_request' \|\| github\.event_name == 'merge_group'/,
  );
  assert.match(pullRequestE2eJob, /load: true/);
  assert.match(pullRequestE2eJob, /just e2e tests\/e2e\/ --browser-channel chrome/);
  assert.doesNotMatch(pullRequestE2eJob, /push: true|secrets\.|packages: write|needs:/);
});

test('integration suites share the hosted browser job', () => {
  const integrationJob = publishWorkflow.slice(
    publishWorkflow.indexOf('  integration-tests:'),
    publishWorkflow.indexOf('  frontend-tests:'),
  );

  assert.match(integrationJob, /runs-on: ubuntu-24\.04/);
  assert.match(integrationJob, /run: just integration/);
});

test('Linux package installation is retried and time-bounded', () => {
  assert.equal(
    [...desktopWorkflow.matchAll(/bash \.github\/scripts\/install-apt-packages\.sh/g)]
      .length,
    2,
  );
  assert.doesNotMatch(desktopWorkflow, /sudo apt-get/);
  assert.match(aptInstaller, /readonly max_attempts=3/);
  assert.match(aptInstaller, /readonly command_timeout=600/);
  assert.match(aptInstaller, /sudo dpkg --configure -a/);
  assert.match(aptInstaller, /Acquire::Retries=3/);
  assert.match(aptInstaller, /Acquire::http::Timeout=30/);
  assert.match(aptInstaller, /Acquire::https::Timeout=30/);
  assert.match(aptInstaller, /DPkg::Lock::Timeout=120/);
});


test('Monday autoship publishes app records without PR or workflow-dispatch write permissions', async () => {
  const workflow = await read('../.github/workflows/container-release.yml');
  assert.match(workflow, /cron: '0 10 \* \* 1'/);
  assert.match(workflow, /timezone: America\/Chicago/);
  assert.match(workflow, /actions: read/);
  assert.doesNotMatch(workflow, /pull-requests:|actions: write|git push|gh pr|prepare-app-release-pr/);
  assert.match(workflow, /persist-credentials: false/);
  assert.match(workflow, /publish-app-release\.mjs/);
  assert.match(workflow, /DRY_RUN: \$\{\{ inputs\.dry_run \}\}/);
  assert.match(workflow, /releases\?per_page=100/);
});
