"""Resume an exact WT-bound Pi session instead of picking the primary or a recent conversation."""
import json
from pathlib import Path
import subprocess
import shutil
from uuid import uuid4

from assignment_case import prompt
from navigation_case import press
from observations import wait_for
from prompt_open import coordinator, response, visible_checkout


def atlas_project(env):
    root = Path(env['HOME']) / 'Projects/Atlas'
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(root)], env=env, check=True)
    for key, val in [('user.name', 'Fixture'), ('user.email', 'fixture@example.invalid')]:
        subprocess.run(['git', '-C', root, 'config', key, val], env=env, check=True)
    subprocess.run(['git', '-C', root, 'commit', '-qm', 'fixture', '--allow-empty'], env=env, check=True)
    return root


def managed_atlas(env):
    root = atlas_project(env)
    result = subprocess.check_output(['wt', 'new', 'draft', '--local', '--json'], env=env, cwd=root)
    return Path(json.loads(result)['transition']['targetPath'])


def check_explicit_linked(test):
    primary = atlas_project(test.env)
    linked = primary.with_name('Atlas-linked')
    subprocess.run(['git', '-C', primary, 'worktree', 'add', '-qb', 'manual', linked], env=test.env, check=True)
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Fire up Atlas in the explicit linked checkout')
    test.assertIn('I received ERR_DEMO in the checkout.', response(transcript, offset))
    visible_checkout(test, linked)
    paths = subprocess.check_output(['git', '-C', primary, 'worktree', 'list', '--porcelain'], env=test.env, text=True)
    test.assertEqual([p[9:] for p in paths.splitlines() if p.startswith('worktree ')], [str(primary), str(linked)])


def check_reserved_project(test):
    root = atlas_project(test.env)
    git = ['git', '-C', root]
    subprocess.run([*git, 'config', 'wt.project', 'Bernstein'], env=test.env, check=True)
    def inventory():
        trees = json.loads(subprocess.check_output(['wt', 'list', '--all', '--json'], cwd=root, env=test.env))['worktrees']
        branches = subprocess.check_output([*git, 'for-each-ref', '--format=%(refname)', 'refs/heads'], env=test.env)
        return [tree['path'] for tree in trees], branches
    before = inventory()
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Fire up Atlas by path and investigate ERR_DEMO')
    reply = response(transcript, offset)
    test.assertIn('Bernstein is reserved', reply)
    test.assertEqual(inventory(), before, 'Rejected work must not leave a checkout or branch')
    test.assertEqual(test.gui_client().get('focused_pane_id'), pane)


def check_retry_first_binding(test):
    root = atlas_project(test.env)
    tools = test.root / 'slow-start'
    tools.mkdir()
    wrapper = tools / 'pi'
    wrapper.write_text('#!/bin/sh\nset -eu\nif [ "${PWD##*/}" = draft ]; then\n'
                       '  touch "$HOME/starting"; while [ ! -f "$HOME/continue" ]; do sleep 0.1; done\n'
                       'fi\nexec "$REAL_PI" "$@"\n')
    wrapper.chmod(0o700)
    test.env.update(REAL_PI=shutil.which('pi', path=test.env['PATH']), PATH=f"{tools}:{test.env['PATH']}")
    pane, transcript = coordinator(test)
    prompt(test, pane, 'Fire up Atlas as draft')
    home = Path(test.env['HOME'])
    wait_for('new checkout Pi paused before readiness', (home / 'starting').exists)
    test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', '\x1b')
    wait_for('coordinator stopped before dispatch', lambda: '"aborted"' in transcript.read_text())
    (home / 'continue').touch()
    tree, = [t for t in json.loads(subprocess.check_output(['wt', 'list', '--json'], cwd=root, env=test.env))['worktrees'] if t['managed']]
    checkout = Path(tree['path'])
    def binding():
        return json.loads(subprocess.check_output(['wt', 'session', 'inspect', 'draft', '--harness', 'pi'],
                                                  cwd=checkout, env=test.env))['conversation']
    test.assertIsNone(binding())
    worker, = [p['pane_id'] for p in test.list_panes(server=True) if p['workspace'] == 'Atlas' and not p['left_col']]
    events = test.root / f'events-{worker}'
    wait_for('interrupted worker ready for explicit retry', events.exists)
    test.assertNotIn('bernstein-assignment', events.read_text())
    offset = transcript.stat().st_size
    prompt(test, pane, 'Investigate draft via Atlas path')
    reply = response(transcript, offset)
    test.assertIn('I received ERR_DEMO in the checkout.', reply)
    test.assertIn('no WT-saved Pi conversation', reply)
    first = visible_checkout(test, checkout)
    test.assertIsNone(binding(), 'a later request must not claim an existing unbound worktree')
    press(test, first[0], 'b')
    test.wait_workspace('Bernstein')
    offset = transcript.stat().st_size
    prompt(test, pane, 'Resume draft via Atlas path')
    test.assertIn('No WT-saved Pi conversation', response(transcript, offset))
    test.assertEqual(test.gui_client()['workspace'], 'Bernstein')


def worker_token(test, pane, checkout):
    headers = subprocess.check_output(['curl', '--silent', '--show-error', '--fail', '--max-time', '5', '--unix-socket',
        str(test.server_socket.with_name(f'bs-{pane}.sock')), '--head', '--get', '--data-urlencode', f'root={checkout}',
        'http://localhost/session-identity'], text=True)
    return next(line.split(':', 1)[1].strip() for line in headers.splitlines() if line.lower().startswith('x-bernstein-target:'))


def check_stale_startup(test):
    checkout = managed_atlas(test.env)
    branch = subprocess.check_output(['git', '-C', checkout, 'branch', '--show-current'], env=test.env, text=True).strip()
    tools = test.root / 'startup-bin'
    tools.mkdir()
    wrapper = tools / 'pi'
    wrapper.write_text('#!/bin/sh\nset -eu\nif [ "$PWD" = "$DRAFT" ]; then git switch -qc changed; fi\nexec "$REAL_PI" "$@"\n')
    wrapper.chmod(0o700)
    test.env.update(DRAFT=str(checkout), REAL_PI=shutil.which('pi', path=test.env['PATH']), PATH=f"{tools}:{test.env['PATH']}")
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Check draft startup')
    reply = response(transcript, offset)
    test.assertEqual(subprocess.check_output(['git', '-C', checkout, 'branch', '--show-current'], env=test.env, text=True).strip(), 'changed')
    test.assertIn('stale', reply.lower(), reply)
    test.assertEqual(test.gui_client()['workspace'], 'Bernstein')
    worker, = [p['pane_id'] for p in test.list_panes(server=True) if p['workspace'] == 'Atlas' and not p['left_col']]
    events = test.root / f'events-{worker}'
    test.assertNotIn('bernstein-assignment', events.read_text())

    # A selection valid at readiness can still become stale by the time the POST arrives.
    subprocess.run(['git', '-C', checkout, 'switch', '-q', branch], env=test.env, check=True)
    saved = test.root / 'late.jsonl'
    saved.write_text(json.dumps({'type': 'session', 'id': str(uuid4()), 'cwd': str(checkout)}) + '\n')
    subprocess.run(['wt', 'session', 'bind', 'draft', '--harness', 'pi', '--conversation', saved],
                   cwd=checkout, env=test.env, check=True, stdout=subprocess.DEVNULL)
    body = {'root': str(checkout), 'project': 'Atlas', 'branch': branch, 'task': 'draft', 'session': None,
            'assignment': 'This must not reach Pi', 'bindTask': 'draft', 'token': worker_token(test, worker, checkout), 'operation': '0' * 64}
    result = subprocess.check_output(['curl', '--silent', '--show-error', '--max-time', '5', '--unix-socket',
        str(test.server_socket.with_name(f'bs-{worker}.sock')), '--data-binary', json.dumps(body), '--write-out',
        ' %{http_code}', 'http://localhost/assign-checked'], text=True)
    test.assertIn('stale', result.lower(), result)
    test.assertTrue(result.endswith(' 400'), result)
    test.assertNotIn('bernstein-assignment', events.read_text())
    binding = json.loads(subprocess.check_output(['wt', 'session', 'inspect', 'draft', '--harness', 'pi'], cwd=checkout, env=test.env))
    test.assertEqual(binding['conversation'], str(saved))


def check_alias_replay(test):
    root = atlas_project(test.env)
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Audit Atlas diagnostics via alias')
    reply = response(transcript, offset)
    trees = json.loads(subprocess.check_output(['wt', 'list', '--json'], cwd=root, env=test.env))['worktrees']
    tasks = [tree for tree in trees if tree['managed']]
    test.assertEqual([tree['task'] for tree in tasks], ['audit-diagnostics'])
    test.assertIn('Assignment reply too large', reply)
    test.assertIn('not sent again', reply)
    _, _, worker, _, _ = visible_checkout(test, Path(tasks[0]['path']))
    messages = [json.loads(line)['value'] for line in (test.root / f'events-{worker}').read_text().splitlines()]
    test.assertEqual(sum(isinstance(m, dict) and m.get('customType') == 'bernstein-assignment' for m in messages), 1)


def check_cross_route_replay(test):
    checkout = managed_atlas(test.env)
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Open draft via Atlas path')
    test.assertIn('Opened', response(transcript, offset))
    gui, _, worker, _, _ = visible_checkout(test, checkout)
    press(test, gui, 'b')
    test.wait_workspace('Bernstein')
    offset = transcript.stat().st_size
    prompt(test, pane, 'Audit Atlas diagnostics in background')
    reply = response(transcript, offset)
    trees = json.loads(subprocess.check_output(['wt', 'list', '--json'], cwd=checkout, env=test.env))['worktrees']
    test.assertEqual([t['task'] for t in trees if t['managed']], ['draft'])
    test.assertIn('Assignment reply too large', reply)
    test.assertIn('not sent again', reply)
    test.assertEqual(test.gui_client()['focused_pane_id'], pane)
    messages = [json.loads(line)['value'] for line in (test.root / f'events-{worker}').read_text().splitlines()]
    test.assertEqual(sum(isinstance(m, dict) and m.get('customType') == 'bernstein-assignment' for m in messages), 1)


def check_dispatch_replay(test):
    checkout = managed_atlas(test.env)
    pane, transcript = coordinator(test)
    for count, request in enumerate(('Audit Atlas diagnostics', 'Audit Atlas diagnostics again'), start=1):
        offset = transcript.stat().st_size
        prompt(test, pane, request)
        reply = response(transcript, offset)
        gui, _, worker, _, _ = visible_checkout(test, checkout)
        messages = [json.loads(line)['value'] for line in (test.root / f'events-{worker}').read_text().splitlines()]
        assignments = [m for m in messages if isinstance(m, dict) and m.get('customType') == 'bernstein-assignment']
        test.assertEqual(len(assignments), count, 'one assignment per explicit user request, not per model tool call')
        binding = json.loads(subprocess.check_output(['wt', 'session', 'inspect', 'draft', '--harness', 'pi'], cwd=checkout, env=test.env))
        test.assertIsNone(binding['conversation'], 'do not claim an unrelated, previously unbound task')
        test.assertIn('Assignment reply too large' if count == 1 else 'Diagnostics checked.', reply)
        test.assertIn('not sent again', reply)
        operation = assignments[-1]['details']['id']
        status = subprocess.check_output(['curl', '--silent', '--show-error', '--max-time', '5', '--unix-socket',
            str(test.server_socket.with_name(f'bs-{worker}.sock')), '--data-binary', json.dumps({
                'root': str(checkout), 'assignment': 'Check the diagnostics.', 'operation': operation, 'token': worker_token(test, worker, checkout),
            }), '--write-out', ' %{http_code}', 'http://localhost/assign-checked'], text=True)
        test.assertEqual(status, 'Assignment already received; not sent again 409')
        if count == 1:
            press(test, gui, 'b')
            test.wait_workspace('Bernstein')


def bound_draft(test):
    checkout = managed_atlas(test.env)
    saved = test.root / 'saved conversation.jsonl'
    session = str(uuid4())
    saved.write_text(json.dumps({'type': 'session', 'version': 3, 'id': session, 'cwd': str(checkout),
                                 'timestamp': '2025-01-01T00:00:00.000Z'}) + '\n')
    subprocess.run(['wt', 'session', 'bind', 'draft', '--harness', 'pi', '--conversation', str(saved)],
                   cwd=checkout, env=test.env, check=True, stdout=subprocess.DEVNULL)
    return checkout, saved, session


def check_unconfirmed_assignment(test):
    checkout, saved, _ = bound_draft(test)
    tools = test.root / 'move-before-pi'
    tools.mkdir()
    wrapper = tools / 'pi'
    wrapper.write_text('#!/bin/sh\nset -eu\nif [ "$PWD" = "$DRAFT" ]; then\n'
                       '  mv "$SAVED" "$SAVED.backup.jsonl"\nfi\nexport PATH="${0%/*}:$PATH"\nexec "$REAL_PI" "$@"\n')
    wrapper.chmod(0o700)
    test.env.update(DRAFT=str(checkout), SAVED=str(saved), REAL_PI=shutil.which('pi', path=test.env['PATH']),
                    PATH=f"{tools}:{test.env['PATH']}")
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Investigate draft via Atlas path')
    reply = response(transcript, offset)
    worker, = [p for p in test.list_panes(server=True) if p['workspace'] == 'Atlas' and not p['left_col']]
    test.process_id(worker, 'pi')
    test.assertIn(f"pane {worker['pane_id']}; no assignment sent", reply)
    test.assertEqual(test.gui_client()['workspace'], 'Bernstein')
    test.assertNotIn('bernstein-assignment', (test.root / f"events-{worker['pane_id']}").read_text())


def check_missing_file_navigation(test):
    checkout, saved, _ = bound_draft(test)
    saved.unlink()
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Open draft via Atlas path')
    reply = response(transcript, offset)
    test.assertIn(f'Opened {checkout}', reply)
    test.assertIn('saved Pi conversation file is missing', reply)
    test.wait_workspace('Atlas')
    panes = sorted((p for p in test.list_panes(server=True) if p['workspace'] == 'Atlas'), key=lambda p: p['top_row'])
    test.assertEqual(len(panes), 2)
    for p, program in zip(panes, ('bash', 'nvim')):
        test.process_id(p, program)
    test.assertFalse(saved.exists())


def check_named_task_by_path(test):
    checkout, _, session = bound_draft(test)
    pane, transcript = coordinator(test)
    offset = transcript.stat().st_size
    prompt(test, pane, 'Resume draft via Atlas path')
    test.assertIn(f'Resumed {checkout}', response(transcript, offset))
    first = visible_checkout(test, checkout)
    test.assertEqual(first[-1], session)
    press(test, first[0], 'b')
    test.wait_workspace('Bernstein')
    offset = transcript.stat().st_size
    prompt(test, pane, 'Investigate draft via Atlas path')
    test.assertIn('I received ERR_DEMO in the checkout.', response(transcript, offset))
    test.assertEqual(visible_checkout(test, checkout), first)


def check_resume(test):
    checkout, saved, session = bound_draft(test)
    pane, transcript = coordinator(test)
    def resume():
        offset = transcript.stat().st_size
        prompt(test, pane, 'Resume Atlas in its only worktree')
        test.assertIn(str(checkout), response(transcript, offset))
        return visible_checkout(test, checkout)
    backup = saved.with_name('backup.jsonl')
    backup.write_bytes(saved.read_bytes())
    offset = transcript.stat().st_size
    prompt(test, pane, 'Resume Atlas in its only worktree')
    test.assertIn('ambiguous', response(transcript, offset))
    test.assertFalse(any(p['workspace'] == 'Atlas' for p in test.list_panes(server=True)))
    backup.unlink()
    first = resume()
    test.assertEqual(first[-1], session)
    press(test, first[0], 'b')
    test.wait_workspace('Bernstein')
    test.assertEqual(resume(), first)

    # Restore a different conversation to the WT-bound filename while the first Pi stays live.
    header = json.loads(saved.read_text().splitlines()[0])
    header['id'] = str(uuid4())
    saved.write_text(json.dumps(header) + '\n')
    press(test, first[0], 'b')
    test.wait_workspace('Bernstein')
    def resume_restored():
        offset = transcript.stat().st_size
        prompt(test, pane, 'Resume Atlas in its only worktree')
        test.assertIn(f'Resumed {checkout}', response(transcript, offset))
        test.wait_workspace('Atlas')
        def focused_restored():
            workers = [p['pane_id'] for p in test.list_panes() if p['workspace'] == 'Atlas' and p['left_col'] == 0]
            focused = test.gui_client().get('focused_pane_id')
            return focused if len(workers) == 2 and first[0] in workers and focused in workers and focused != first[0] else None
        focused = wait_for('restored Pi focused alongside original Pi', focused_restored)
        workers = [p for p in test.list_panes(server=True) if p['workspace'] == 'Atlas' and p['left_col'] == 0]
        old, = [p for p in workers if p['pane_id'] == first[2]]
        new, = [p for p in workers if p['pane_id'] != first[2]]
        test.assertEqual(test.process_id(old, 'pi'), first[3])
        events = test.root / f'events-{new["pane_id"]}'
        test.assertEqual(json.loads(events.read_text().splitlines()[0])['id'], header['id'])
        return focused, new['pane_id'], test.process_id(new, 'pi')

    restored = resume_restored()
    press(test, restored[0], 'b')
    test.wait_workspace('Bernstein')
    test.assertEqual(resume_restored(), restored, 'reuse the matching worker even when it is not first')

    # Even if the caller already probed readiness, the old worker must reject a mismatched POST.
    result = subprocess.check_output(['curl', '--silent', '--show-error', '--max-time', '5', '--unix-socket',
        str(test.server_socket.with_name(f'bs-{first[2]}.sock')), '--data-binary', json.dumps({
            'root': str(checkout), 'session': {'file': str(saved), 'id': header['id']}, 'assignment': 'wrong recipient',
            'token': worker_token(test, first[2], checkout), 'operation': '0' * 64,
        }), '--write-out', ' %{http_code}', 'http://localhost/assign-checked'], text=True)
    test.assertIn('Pi conversation no longer matches the target', result)
    test.assertTrue(result.endswith(' 400'), result)
    test.assertNotIn('wrong recipient', (test.root / f'events-{first[2]}').read_text())
    press(test, restored[0], 'b')
    test.wait_workspace('Bernstein')
    choose_background_conversation(test, pane, transcript, checkout, first[2], session, restored[1], header['id'])


def choose_background_conversation(test, pane, transcript, checkout, old, old_id, restored, restored_id):
    def received(worker):
        records = [json.loads(line)['value'] for line in (test.root / f'events-{worker}').read_text().splitlines()]
        return sum(isinstance(m, dict) and m.get('customType') == 'bernstein-assignment' for m in records)

    for keys, expected in [('\x1b', 'No assignment sent'), ('\r', 'Worker reports branch')]:
        offset = transcript.stat().st_size
        prompt(test, pane, 'Ask Atlas for its branch.')
        def offered():
            test.assertEqual((received(old), received(restored)), (0, 0), 'assignment arrived before conversation selection')
            text = test.cli('get-text', '--pane-id', str(pane))
            return old_id in text and restored_id in text and f'Pane {old}' in text and f'Pane {restored}' in text
        wait_for('both live conversations offered', offered)
        test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', keys)
        test.assertIn(expected, response(transcript, offset))
        client = test.gui_client()
        test.assertEqual((client.get('workspace'), client.get('focused_pane_id')), ('Bernstein', pane))
    # The same checkout path is not enough: a token from the selected Pi cannot authorize its sibling.
    curl = ['curl', '--silent', '--show-error', '--max-time', '5', '--unix-socket']
    token = worker_token(test, old, checkout)
    rejection = subprocess.check_output([*curl, str(test.server_socket.with_name(f'bs-{restored}.sock')),
        '--data-binary', json.dumps({'root': str(checkout), 'assignment': 'wrong conversation', 'token': token, 'operation': '0' * 64}),
        '--write-out', ' %{http_code}', 'http://localhost/assign-checked'], text=True)
    test.assertIn('conversation no longer matches', rejection)
    test.assertTrue(rejection.endswith(' 400'), rejection)
    test.assertEqual((received(old), received(restored)), (1, 0))
