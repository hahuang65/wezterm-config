"""Exercise a coordinator tool call, its visible switch, and checkout reuse."""
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit, unquote

from assignment_case import prompt
from assignment_model import configure_model
from navigation_case import obsolete_bernstein_path, press, start_navigation_gui
from observations import wait_for


def coordinator(test):
    configure_model(test)
    start_navigation_gui(test, gui_path=obsolete_bernstein_path(test))
    press(test, test.origin, 'b')
    test.wait_workspace('Bernstein')
    pane = test.gui_layout()[0]['pane_id']
    remote = test.identity()[0][1]
    transcript = test.root / f'events-{remote}'
    wait_for('coordinator Pi ready', transcript.exists)
    return pane, transcript


def response(transcript, offset):
    def answered():
        for line in transcript.read_bytes()[offset:].splitlines():
            msg = json.loads(line)['value']
            if isinstance(msg, dict) and msg.get('stopReason') == 'stop':
                return str(msg['content'])
    return wait_for('coordinator open reply', answered)


def open_atlas(test, pane, transcript, root):
    offset = transcript.stat().st_size
    prompt(test, pane, 'Open Atlas')
    test.assertIn(str(root), response(transcript, offset))
    return visible_checkout(test, root)


def visible_checkout(test, root):
    test.wait_workspace('Atlas')

    def visible():
        panes = [p for p in test.list_panes() if p['workspace'] == 'Atlas' and
                 Path(unquote(urlsplit(p['cwd']).path)) == root]
        if len(panes) == 3:
            left = min(panes, key=lambda p: p['left_col'])
            if test.gui_client().get('focused_pane_id') == left['pane_id']:
                return left['pane_id']
    gui_pane = wait_for('GUI shows selected checkout Pi', visible)
    remote, = [p for p in test.list_panes(server=True) if p['workspace'] == 'Atlas' and
               p['left_col'] == 0 and Path(unquote(urlsplit(p['cwd']).path)) == root]
    events = test.root / f'events-{remote["pane_id"]}'
    wait_for('checkout Pi ready', events.exists)
    session = json.loads(events.read_text().splitlines()[0])['id']
    return gui_pane, remote['tab_id'], remote['pane_id'], test.process_id(remote, 'pi'), session


def check_prompt_open(test):
    home = Path(test.env['HOME'])
    scratch = home / 'Downloads/Atlas'
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(scratch)], env=test.env, check=True)
    pane, transcript = coordinator(test)
    first = open_atlas(test, pane, transcript, scratch)
    test.assertNotEqual(subprocess.run(['git', '-C', str(scratch), 'rev-parse', '--verify', '--quiet', 'HEAD'],
                                       env=test.env).returncode, 0)

    subprocess.run(['git', '-C', str(scratch), '-c', 'user.name=Fixture', '-c', 'user.email=test@invalid',
                    'commit', '-q', '--allow-empty', '-m', 'fixture'], env=test.env, check=True)
    permanent = home / 'Projects/team/Atlas'
    permanent.parent.mkdir(parents=True)
    subprocess.run(['git', 'clone', '-q', str(scratch), str(permanent)], env=test.env, check=True)
    press(test, first[0], 'b')
    test.wait_workspace('Bernstein')
    second = open_atlas(test, pane, transcript, permanent)
    press(test, second[0], 'b')
    test.wait_workspace('Bernstein')
    test.assertEqual(open_atlas(test, pane, transcript, permanent), second)


def check_open_with_work(test, *, related=False, choose_new=False):
    root = Path(test.env['HOME']) / 'Projects/Atlas'
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(root)], env=test.env, check=True)
    subprocess.run(['git', '-C', root, 'config', 'wt.initials', 'fx'], env=test.env, check=True)
    subprocess.run(['git', '-C', root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'seed', '--allow-empty'], env=test.env, check=True)
    existing = ['theme-colors'] + (['coordinator-diagnostics'] if related else [])
    for task in existing:
        subprocess.run(['wt', 'new', task, '--local', '--json'], cwd=root, env=test.env, check=True, capture_output=True)
    pane, transcript = coordinator(test)
    def investigate():
        offset = transcript.stat().st_size
        prompt(test, pane, 'Fire up Atlas and investigate ERR_DEMO from the original prompt')
        return offset
    def offered():
        text = test.cli('get-text', '--pane-id', str(pane))
        if 'Use a related worktree' not in text:
            return False
        test.assertIn('coordinator-diagnostics', text)
        test.assertIn('Create a new worktree', text)
        test.assertNotIn('theme-colors —', text)
        return True
    offset = investigate()
    if related:
        wait_for('related task or new worktree', offered)
        test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', '\x1b')
        test.assertIn('Canceled', response(transcript, offset))
        test.assertFalse(any(p['workspace'] == 'Atlas' for p in test.list_panes(server=True)))
        offset = investigate()
        wait_for('related task offered again', offered)
        test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', '\x1b[B\r' if choose_new else '\r')
    reply = response(transcript, offset)
    test.assertIn('I received ERR_DEMO in the checkout.', reply)
    trees = json.loads(subprocess.check_output(['wt', 'list', '--json'], cwd=root, env=test.env))['worktrees']
    destination = 'coordinator-diagnostics' if related and not choose_new else 'investigate-prompt-errors'
    test.assertEqual({t['task'] for t in trees if t['managed']}, {*existing, destination})
    task = Path(next(t['path'] for t in trees if t['task'] == destination))
    _, _, worker, _, session = visible_checkout(test, task)
    if destination not in existing:
        bound = json.loads(subprocess.check_output(['wt', 'session', 'inspect', destination, '--harness', 'pi'], cwd=task, env=test.env))
        test.assertIsNotNone(bound['conversation'], 'newly delegated work must be resumable')
        header = json.loads(Path(bound['conversation']).read_text().splitlines()[0])
        test.assertEqual((header['id'], Path(header['cwd'])), (session, task))
    test.assertFalse(any(p['workspace'] == 'Atlas' and p['cwd'] == root.as_uri() for p in test.list_panes(server=True)))
    messages = [json.loads(line)['value'] for line in (test.root / f'events-{worker}').read_text().splitlines()]
    assignments = [m['content'] for m in messages if isinstance(m, dict) and m.get('customType') == 'bernstein-assignment']
    test.assertEqual(assignments, ['Assignment from Bernstein:\nInvestigate ERR_DEMO from the original prompt'])


def check_reopen_rearranged_worker(test):
    home = Path(test.env['HOME'])
    root = home / 'Projects/Atlas'
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(root)], env=test.env, check=True)
    pane, transcript = coordinator(test)
    gui_worker, tab, worker, pid, session = open_atlas(test, pane, transcript, root)
    shell = int(test.cli('split-pane', '--left', '--pane-id', str(worker), '--cwd', str(root), server=True))

    def atlas_panes():
        return {p['pane_id']: p for p in test.list_panes(server=True) if p['workspace'] == 'Atlas'}

    def split_at(path):
        rows = atlas_panes()
        left = rows.get(shell, {})
        return (left.get('left_col') == 0 and rows[worker]['left_col'] > 0 and left.get('cwd')
                and Path(unquote(urlsplit(left['cwd']).path)).resolve() == path)

    wait_for('new shell to the left of the worker', lambda: split_at(root))
    original = {(p['tab_id'], p['pane_id']) for p in atlas_panes().values()}
    for path in (home, root):
        test.cli('send-text', '--no-paste', '--pane-id', str(shell), '--', f'cd "{path}"\r', server=True)
        wait_for(f'left shell moved to {path}', lambda: split_at(path))
        test.select_invoking_shell(gui_worker)
        press(test, gui_worker, 'b')
        test.wait_workspace('Bernstein')
        offset = transcript.stat().st_size
        prompt(test, pane, 'Open Atlas')
        test.assertIn(str(root), response(transcript, offset))
        test.wait_workspace('Atlas')
        current = atlas_panes()
        test.assertEqual({(p['tab_id'], p['pane_id']) for p in current.values()}, original)
        wait_for('original worker focused after reopen', lambda: test.gui_client().get('focused_pane_id') == gui_worker)
        test.assertEqual((current[worker]['tab_id'], test.process_id(current[worker], 'pi')), (tab, pid))
        history = (test.root / f'events-{worker}').read_text().splitlines()
        test.assertEqual({json.loads(line)['id'] for line in history}, {session})


def check_prompt_open_choice(test):
    home = Path(test.env['HOME'])
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Open Atlas')
    test.assertIn('No matching Git checkout', response(transcript, offset))
    test.assertEqual(test.gui_client().get('workspace'), 'Bernstein')
    scratch = home / 'Downloads/Atlas'
    subprocess.run(['git', 'init', '-q', '-b', 'draft', str(scratch)], env=test.env, check=True)
    blocked = home / 'Projects/private'
    blocked.mkdir(parents=True)
    blocked.chmod(0)
    try:
        offset = transcript.stat().st_size
        prompt(test, pane, 'Open Atlas')
        reply = response(transcript, offset)
        test.assertIn('Search incomplete', reply)
        test.assertIn('explicit path', reply)
        test.assertNotIn('No matching Git checkout', reply)
        test.assertEqual(test.gui_client().get('workspace'), 'Bernstein')
        test.assertFalse(any(p['workspace'] == 'Atlas' for p in test.list_panes(server=True)))
    finally:
        blocked.chmod(0o700)
    roots = [home / '.dotfiles/Atlas', home / 'Projects/repo']
    for branch, root in zip(('config', 'main'), roots):
        subprocess.run(['git', 'init', '-q', '-b', branch, str(root)], env=test.env, check=True)

    broken_config = ['git', '-C', str(roots[1]), 'config']
    subprocess.run([*broken_config, 'wt.project', 'Atlas'], env=test.env, check=True)
    subprocess.run([*broken_config, 'wt.base', 'invalid..branch'], env=test.env, check=True)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Open Atlas')
    def partial_choices():
        text = test.cli('get-text', '--pane-id', str(pane))
        return 'Search incomplete' in text and str(roots[1]) in text and f'config — {roots[0]}' in text
    wait_for('warning alongside sole healthy checkout', partial_choices)
    test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', '\x1b')
    test.assertIn('No checkout opened', response(transcript, offset))
    test.assertEqual(test.gui_client().get('workspace'), 'Bernstein')
    subprocess.run([*broken_config, '--unset', 'wt.base'], env=test.env, check=True)

    def choose(keys, before_selection=None):
        offset = transcript.stat().st_size
        prompt(test, pane, 'Open Atlas')
        def offered():
            text = test.cli('get-text', '--pane-id', str(pane))
            return all(f'{branch} — {root}' in text for branch, root in zip(('config', 'main'), roots))
        wait_for('both branch and path choices', offered)
        test.assertFalse(any(p['workspace'] == 'Atlas' for p in test.list_panes(server=True)))
        if before_selection:
            before_selection()
        test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', keys)
        return response(transcript, offset)

    test.assertIn('No checkout opened', choose('\x1b'))
    test.assertEqual(test.gui_client().get('workspace'), 'Bernstein')
    parent = home / 'Projects'
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(parent)], env=test.env, check=True)
    metadata = roots[1] / '.git'
    saved = test.root / 'saved-checkout-metadata'
    test.assertIn('stale', choose('\x1b[B\r', lambda: metadata.rename(saved)))
    test.assertEqual((test.gui_client().get('workspace'), test.gui_client().get('focused_pane_id')), ('Bernstein', pane))
    test.assertFalse(any(p['workspace'] == 'Projects' for p in test.list_panes(server=True)))
    saved.rename(metadata)
    def set_branch(branch):
        subprocess.run(['git', '-C', str(roots[1]), 'symbolic-ref', 'HEAD', f'refs/heads/{branch}'],
                       env=test.env, check=True)
    test.assertIn('stale', choose('\x1b[B\r', lambda: set_branch('changed')))
    test.assertEqual(test.gui_client().get('workspace'), 'Bernstein')
    set_branch('main')
    test.assertIn('stale', choose('\x1b[B\r', lambda: set_branch('main\u00a0')))
    test.assertEqual(test.gui_client().get('workspace'), 'Bernstein')
    set_branch('main')
    def set_project(name):
        subprocess.run([*broken_config, 'wt.project', name], env=test.env, check=True)
    test.assertIn('stale', choose('\x1b[B\r', lambda: set_project('Borealis')))
    test.assertEqual((test.gui_client().get('workspace'), test.gui_client().get('focused_pane_id')), ('Bernstein', pane))
    test.assertFalse(any(p['workspace'] == 'Borealis' for p in test.list_panes(server=True)))
    set_project('Atlas')
    test.assertIn(str(roots[1]), choose('\x1b[B\r'))
    visible_checkout(test, roots[1])
