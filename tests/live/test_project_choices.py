"""The coordinator resolves project names without creating a workspace or modifying Git."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from build_binary import build_binary


@unittest.skipUnless(shutil.which('wt') and shutil.which('git'), 'requires WT and Git')
class ProjectChoicesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = build_binary()

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.env = {'HOME': str(self.home), 'PATH': os.environ['PATH'], 'WEZTERM_PANE': '1'}

    def git(self, *args):
        subprocess.run(['git', *map(str, args)], env=self.env, capture_output=True, check=True)

    def discovery(self, query, *, managed=False):
        args = [self.binary, 'checkouts', *(['--managed'] if managed else []), str(query)]
        result = subprocess.run(args, env=self.env, capture_output=True,
                                cwd=self.home, text=True, check=True, timeout=10)
        return json.loads(result.stdout)

    def choices(self, query):
        return {(Path(row['path']), row['branch']) for row in self.discovery(query)['checkouts']}

    def test_denied_server_socket_lookup_never_requests_mux_startup(self):
        checkout = self.home / 'Atlas'
        self.git('init', '-q', '-b', 'main', checkout)
        private = self.home / 'private'
        private.mkdir()
        (self.home / 'sock').symlink_to(private / 'sock')
        private.chmod(0)
        self.addCleanup(private.chmod, 0o700)
        tools = self.home / 'bin'
        tools.mkdir()
        (tools / 'wezterm').symlink_to(Path(__file__).resolve().parents[1] / 'fixtures/wezterm')
        calls = self.home / 'calls'
        env = {**self.env, 'PATH': f"{tools}:{self.env['PATH']}", 'listing': '[]', 'calls': str(calls),
               'WEZTERM_UNIX_SOCKET': str(self.home / 'gui-sock-test')}
        result = subprocess.run([self.binary, 'open', str(checkout)], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Permission denied', result.stderr)
        self.assertEqual(calls.read_text().splitlines(), ['--skip-config cli --no-auto-start list --format json'])

    def test_open_choice_rechecks_branch_after_tab_lookup(self):
        root = self.home / 'Atlas'
        self.git('init', '-q', '-b', 'main', root)
        tools = self.home / 'bin'
        tools.mkdir()
        cli = tools / 'wezterm'
        cli.write_text('#!/bin/sh\nset -eu\necho "$*" >> "$HOME/calls"\n'
                       'case "$*" in *"list --format json") git -C "$HOME/Atlas" symbolic-ref HEAD refs/heads/new; '
                       'echo "$listing";; esac\n')
        cli.chmod(0o700)
        listing = [{'workspace': 'Atlas', 'window_id': 1, 'pane_id': 3, 'left_col': 0, 'cwd': root.as_uri()}]
        env = {**self.env, 'PATH': f"{tools}:{self.env['PATH']}", 'listing': json.dumps(listing),
               'WEZTERM_UNIX_SOCKET': str(self.home / 'gui-sock-test')}
        result = subprocess.run([self.binary, 'open-choice', str(root), 'main', 'Atlas'],
                                env=env, capture_output=True, text=True)
        self.assertIn('stale', result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertEqual((self.home / 'calls').read_text().splitlines(),
                         ['--skip-config cli --no-auto-start list --format json'])

    def test_open_choice_rechecks_unborn_branch_after_final_label_retry(self):
        root = self.home / 'My Project'
        self.git('init', '-q', '-b', 'main', root)
        tools = self.home / 'bin'
        tools.mkdir()
        (tools / 'wezterm').symlink_to(Path(__file__).resolve().parents[1] / 'fixtures/wezterm')
        calls = self.home / 'calls'
        # Change HEAD during the safe-label retry only after the tab lookup has run.
        wt = tools / 'wt'
        wt.write_text('#!/bin/sh\nset -eu\nif [ -e "$calls" ] && [ -n "${GIT_CONFIG_COUNT:-}" ]; then\n'
                      '  git symbolic-ref HEAD refs/heads/switched\nfi\nexec "$WT" "$@"\n')
        wt.chmod(0o700)
        listing = [{'workspace': 'My-Project', 'window_id': 1, 'pane_id': 3, 'left_col': 0, 'cwd': root.as_uri()}]
        env = {**self.env, 'PATH': f"{tools}:{self.env['PATH']}", 'WT': shutil.which('wt'),
               'listing': json.dumps(listing), 'calls': str(calls)}
        result = subprocess.run([self.binary, 'open-choice', str(root), 'main', 'My-Project'],
                                env=env, capture_output=True, text=True)
        self.assertEqual((root / '.git/HEAD').read_text(), 'ref: refs/heads/switched\n')
        self.assertEqual(calls.read_text().splitlines(), ['list --format json'])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('stale', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_prompt_path_must_be_checkout_root(self):
        atlas = self.home / 'Projects/Atlas'
        self.git('init', '-q', '-b', 'main', atlas)
        scratch = atlas / 'scratch'
        scratch.mkdir()
        result = subprocess.run([self.binary, 'checkouts', str(scratch)], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('checkout root', result.stderr)
        alias = self.home / 'alias'
        alias.symlink_to(atlas)
        self.assertEqual(self.choices(alias), {(atlas, 'main')})

    def test_only_primary_path_with_task_selector_expands_to_managed_siblings(self):
        root = self.home / 'Projects/Atlas'
        self.git('init', '-q', '-b', 'main', root)
        self.git('-C', root, '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                 'commit', '-qm', 'seed', '--allow-empty')
        self.git('-C', root, 'config', 'wt.initials', 'fx')
        tasks = {}
        for name in ('draft', 'other'):
            made = subprocess.check_output(['wt', 'new', name, '--local', '--json'], cwd=root, env=self.env)
            tasks[name] = json.loads(made)['worktree']['path']
        self.assertEqual(self.choices(root), {(root, 'main')})
        for path, expected in [(root, tasks), (tasks['draft'], {'draft': tasks['draft']})]:
            found = self.discovery(path, managed=True)
            self.assertEqual(found['warnings'], [])
            self.assertEqual({row['task']: row['path'] for row in found['checkouts']}, expected)

    def test_large_root_does_not_starve_its_peer_or_trigger_downloads_fallback(self):
        preferred = self.home / '.dotfiles/team/Atlas'
        scratch = self.home / 'Downloads/Atlas'
        for root in (preferred, scratch):
            self.git('init', '-q', '-b', 'main', root)
        bulk = self.home / 'Projects/bulk'
        bulk.mkdir(parents=True)
        for i in range(20000):
            (bulk / str(i)).mkdir()
        found = self.discovery('Atlas')
        self.assertEqual([row['path'] for row in found['checkouts']], [str(preferred)])
        self.assertIn('limit', str(found['warnings']))
        preferred.rename(preferred.with_name('other'))
        miss = self.discovery('Atlas')
        self.assertEqual(miss['checkouts'], [])
        self.assertIn('limit', str(miss['warnings']))
        self.assertEqual(self.choices(scratch), {(scratch, 'main')})

    def test_unreadable_subtree_keeps_healthy_match_and_warning(self):
        healthy = self.home / '.dotfiles/Atlas'
        self.git('init', '-q', '-b', 'main', healthy)
        blocked = self.home / 'Projects/private'
        blocked.mkdir(parents=True)
        blocked.chmod(0)
        self.addCleanup(blocked.chmod, 0o700)
        found = self.discovery('Atlas')
        self.assertEqual(found['checkouts'], [{'path': str(healthy), 'branch': 'main', 'project': 'Atlas'}])
        self.assertIn(str(blocked), str(found['warnings']))

    def test_unreadable_git_metadata_warns_without_hiding_healthy_checkout(self):
        healthy = self.home / 'Projects/Atlas'
        unreadable = self.home / '.dotfiles/Atlas'
        for directory in (healthy, unreadable):
            self.git('init', '-q', '-b', 'main', directory)
        metadata = unreadable / '.git'
        metadata.chmod(0)
        self.addCleanup(metadata.chmod, 0o700)
        found = self.discovery('Atlas')
        self.assertEqual(found['checkouts'], [{'path': str(healthy), 'branch': 'main', 'project': 'Atlas'}])
        self.assertIn(str(unreadable), str(found['warnings']))
        self.assertIn('.git', str(found['warnings']))

    def test_slow_inventory_returns_earlier_match_before_coordinator_timeout(self):
        healthy = self.home / '.dotfiles/Atlas'
        slow = self.home / 'Projects/Atlas'
        for directory in (healthy, slow):
            self.git('init', '-q', '-b', 'main', directory)
        tools = self.home / 'bin'
        tools.mkdir()
        wt = tools / 'wt'
        wt.write_text('#!/bin/sh\nif [ "$PWD" = "$SLOW" ]; then exec sleep 16; fi\nexec "$WT" "$@"\n')
        wt.chmod(0o700)
        env = {**self.env, 'WT': shutil.which('wt'), 'SLOW': str(slow), 'PATH': f"{tools}:{self.env['PATH']}"}
        result = subprocess.run([self.binary, 'checkouts', 'Atlas'], env=env, capture_output=True,
                                check=True, text=True, timeout=15)
        found = json.loads(result.stdout)
        self.assertEqual(found['checkouts'], [{'path': str(healthy), 'branch': 'main', 'project': 'Atlas'}])
        self.assertIn('time', ' '.join(found['warnings']).lower())

    def test_broken_inventory_keeps_healthy_match_and_warning(self):
        healthy = self.home / '.dotfiles/Atlas'
        broken = self.home / 'Projects/Atlas'
        for root in [healthy, broken]:
            self.git('init', '-q', '-b', 'main', root)
        self.git('-C', broken, 'config', 'wt.base', 'not..a.branch')
        found = self.discovery('Atlas')
        self.assertEqual(found['checkouts'], [{'path': str(healthy), 'branch': 'main', 'project': 'Atlas'}])
        self.assertIn(str(broken), str(found['warnings']))
        self.assertIn('wt.base', str(found['warnings']))

    def test_unborn_space_in_basename_keeps_git_and_wt_config(self):
        root = self.home / 'Downloads/My Project'
        self.git('init', '-q', '-b', 'draft', root)
        config = root / '.git/config'
        original = config.read_bytes()
        self.assertEqual(self.choices(root), {(root, 'draft')})
        self.assertEqual(self.choices('My Project'), {(root, 'draft')})
        self.assertEqual(config.read_bytes(), original)
        self.assertFalse((root / '.git/refs/heads/draft').exists())
        self.git('-C', root, 'config', 'wt.base', 'bad..name')
        failed = subprocess.run([self.binary, 'checkouts', str(root)], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('wt.base', failed.stderr)

    def test_unborn_checkout_preserves_newline_in_root(self):
        sibling = self.home / 'Projects/Atlas'
        root = sibling.with_name('Atlas\n')
        self.git('init', '-q', '-b', 'other', sibling)
        self.git('init', '-q', '-b', 'requested', root)
        self.git('-C', root, 'config', 'wt.project', 'Wanted')
        self.assertEqual(self.choices('Wanted'), {(root, 'requested')})
        self.assertEqual(self.choices(root), {(root, 'requested')})

    def test_unborn_branch_preserves_trailing_nonbreaking_space(self):
        root = self.home / 'Projects/Atlas'
        branch = 'main\u00a0'
        self.git('init', '-q', '-b', branch, root)
        self.assertEqual(self.choices(root), {(root, branch)})

    def test_fresh_primary_with_separate_git_metadata(self):
        root = self.home / 'Projects/Beacon'
        metadata = self.home / 'storage/metadata'
        metadata.parent.mkdir()
        self.git('init', '-q', '-b', 'draft', f'--separate-git-dir={metadata}', root)
        before = [(p, p.read_bytes()) for p in (root / '.git', metadata / 'HEAD', metadata / 'config')]
        self.assertEqual(self.choices('Beacon'), {(root, 'draft')})
        self.assertEqual(self.choices(root), {(root, 'draft')})
        self.assertEqual(before, [(p, p.read_bytes()) for p, _ in before])
        self.assertFalse((metadata / 'refs/heads/draft').exists())
        self.git('-C', root, 'config', 'wt.base', 'not..valid')
        self.assertIn('wt.base', str(self.discovery('Beacon')['warnings']))
        self.assertFalse(self.choices('Beacon'))

    def test_empty_repo_does_not_override_unrelated_wt_errors(self):
        root = self.home / 'Downloads/Atlas'
        self.git('init', '-q', '-b', 'main', root)
        self.git('-C', root, 'config', 'wt.base', 'not..a.branch')
        result = subprocess.run([self.binary, 'checkouts', str(root)], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('wt.base', result.stderr)

    def test_registered_hidden_dotfiles_submodule_precedes_downloads(self):
        dotfiles = self.home / '.dotfiles'
        source = self.home / 'fixture'
        registered = dotfiles / '.config/team files/Atlas'
        self.git('init', '-q', '-b', 'main', source)
        self.git('-C', source, '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                 'commit', '-q', '--allow-empty', '-m', 'fixture')
        self.git('init', '-q', dotfiles)
        self.git('-C', dotfiles, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', source,
                 registered.relative_to(dotfiles))
        self.git('init', '-q', dotfiles / '.other/Atlas')
        self.git('init', '-q', '-b', 'draft', self.home / 'Downloads/Atlas')
        self.assertEqual(self.choices('Atlas'), {(registered, 'main')})

        # Keep the index entry and checkout intact; remove only this registration.
        self.git('-C', dotfiles, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', source, 'other')
        self.git('-C', dotfiles, 'config', '-f', '.gitmodules', '--remove-section',
                 f'submodule.{registered.relative_to(dotfiles)}')
        self.assertEqual(self.choices('Atlas'), {(self.home / 'Downloads/Atlas', 'draft')})

    def test_independent_checkout_inside_preferred_repo_precedes_downloads(self):
        team = self.home / 'Projects/team'
        atlas = team / 'Atlas'
        for path, branch in ((team, 'main'), (atlas, 'nested'), (self.home / 'Downloads/Atlas', 'draft')):
            self.git('init', '-q', '-b', branch, path)
        self.assertEqual(self.choices('Atlas'), {(atlas, 'nested')})

    def test_starting_roots_can_match_without_hiding_children(self):
        projects = self.home / 'Projects'
        downloads = self.home / 'Downloads'
        for root in (projects, downloads):
            self.git('init', '-q', '-b', 'main', root)
            self.git('-C', root, 'config', 'wt.project', 'Atlas')
        self.git('init', '-q', '-b', 'draft', downloads / 'Atlas')
        self.assertEqual(self.choices('Atlas'), {(projects, 'main')})
        self.git('init', '-q', '-b', 'nested', projects / 'Atlas')
        self.assertEqual(self.choices('Atlas'), {(projects, 'main'), (projects / 'Atlas', 'nested')})
        self.git('-C', downloads, 'config', 'wt.project', 'Beacon')
        self.assertEqual(self.choices('Beacon'), {(downloads, 'main')})

    def test_configured_name_lookup_preserves_trailing_whitespace(self):
        root = self.home / 'Projects/other'
        exact = 'Beacon\u00a0'
        self.git('init', '-q', '-b', 'main', root)
        self.git('-C', root, 'config', 'wt.project', exact)
        expected = {'checkouts': [{'path': str(root), 'branch': 'main', 'project': 'Beacon'}], 'warnings': []}
        for committed in (False, True):
            with self.subTest(committed=committed):
                if committed:
                    self.git('-C', root, '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                             'commit', '-q', '--allow-empty', '-m', 'fixture')
                self.assertEqual(self.discovery('Beacon'), {'checkouts': [], 'warnings': []})
                self.assertEqual(self.discovery(exact), expected)
        self.git('-C', root, 'config', 'wt.base', 'invalid..branch')
        self.assertIn('wt.base', str(self.discovery(exact)['warnings']))
        self.assertEqual(self.discovery('Beacon'), {'checkouts': [], 'warnings': []})

    def test_many_linked_matches_fit_coordinator_deadline(self):
        root = self.home / 'Projects/primary'
        self.git('init', '-q', '-b', 'main', root)
        self.git('-C', root, '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                 'commit', '-q', '--allow-empty', '-m', 'fixture')
        self.git('-C', root, 'config', 'wt.project', 'Shared')
        expected = {(str(root), 'main')}
        for i in range(1, 36):
            linked = root.parent / str(i)
            self.git('-C', root, 'worktree', 'add', '-q', '-b', f'b{i}', linked)
            expected.add((str(linked), f'b{i}'))
        other = root.parent / 'independent'
        self.git('init', '-q', '-b', 'draft', other)
        self.git('-C', other, 'config', 'wt.project', 'Shared')
        expected.add((str(other), 'draft'))
        result = subprocess.run([self.binary, 'checkouts', 'Shared'], env=self.env, capture_output=True,
                                check=True, text=True, timeout=15)
        found = json.loads(result.stdout)
        self.assertEqual(found['warnings'], [])
        self.assertEqual({(row['path'], row['branch']) for row in found['checkouts']}, expected)

    def test_name_priority_and_exact_path(self):
        scratch = self.home / 'Downloads/Atlas'
        self.git('init', '-q', '-b', 'draft', scratch)
        (self.home / 'Projects/Atlas').mkdir(parents=True)
        self.assertEqual(self.choices('Atlas'), {(scratch, 'draft')})
        self.assertEqual(self.choices('Missing'), set())
        self.assertFalse((scratch / '.git/refs/heads/draft').exists())
        self.assertEqual(self.choices('~/Downloads/Atlas'), {(scratch, 'draft')})

        # The dotfiles parent is a repository, but its config checkouts are separate projects.
        self.git('init', '-q', self.home / '.dotfiles')
        config = self.home / '.dotfiles/Atlas'
        self.git('init', '-q', '-b', 'main', config)
        other = self.home / 'Projects/team/atlas-repo'
        self.git('init', '-q', '-b', 'main', other)
        self.git('-C', other, 'config', 'wt.project', 'Atlas')
        self.git('-C', other, '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                 'commit', '-q', '--allow-empty', '-m', 'fixture')
        linked = self.home / 'branch checkout'
        self.git('-C', other, 'worktree', 'add', '-q', '-b', 'hh/feature', linked)
        self.assertEqual(self.choices('Atlas'), {(other, 'main'), (linked, 'hh/feature'), (config, 'main')})
        self.assertEqual(self.choices(linked), {(linked, 'hh/feature')})
        self.assertEqual(self.choices(scratch), {(scratch, 'draft')})
        self.assertEqual(self.choices('Missing'), set())
