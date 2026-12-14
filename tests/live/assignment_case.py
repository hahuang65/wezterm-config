"""Observe delivery without moving the GUI to the worker or injecting a reply."""
import json
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit
from assignment_model import configure_model
from checkout_view import checkout_roles
from observations import wait_for


def prompt(test, pane_id, text, *, submit='\r'):
    pane = str(pane_id)
    test.cli('send-text', '--no-paste', '--pane-id', pane, '--', text)
    wait_for('prompt visible in editor', lambda: text in test.cli('get-text', '--pane-id', pane))
    test.cli('send-text', '--no-paste', '--pane-id', pane, '--', submit)


def open_checkouts(test, primary, ambiguous):
    test.open_checkout(primary)
    panes = test.project_tab('main')
    if not ambiguous:
        return primary, panes, None
    first_id = test.checkout_processes(panes, primary)[0][3]
    linked = test.root / 'second checkout'
    subprocess.run(['git', '-C', str(primary), 'worktree', 'add', '-q', '-b', 'hh/linked', str(linked)],
                   env=test.env, check=True)
    test.open_checkout(linked, panes[1]['pane_id'])
    return linked, test.project_tab('linked'), test.root / f'events-{first_id}'


def ask_coordinator(test, shell):
    test.select_invoking_shell(shell)
    test.type_command('bernstein', shell)
    test.wait_workspace('Bernstein')
    coordinator, = [p for p in test.list_panes(server=True) if p['workspace'] == 'Bernstein' and p['left_col'] == 0]
    transcript = test.root / f'events-{coordinator["pane_id"]}'
    wait_for('coordinator session ready', transcript.exists)
    left, _ = test.gui_layout()
    pane = left['pane_id']
    wait_for('GUI focused on coordinator before assignment', lambda:
             test.gui_client().get('focused_pane_id') == pane, retry_cli_errors=False)
    prompt(test, pane, 'Ask example for its branch.')
    return pane, transcript


def select_linked(test, pane, first, second):
    wait_for('coordinator asks which example checkout', lambda:
             'Which example checkout?' in test.cli('get-text', '--pane-id', str(pane)))
    for path in (first, second):
        test.assertNotIn('bernstein-assignment', path.read_text())
    # The selector lists physical paths in order: project checkouts/example, then second checkout.
    test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', '\x1b[B\r')


def final_text(transcript):
    for line in transcript.read_text().splitlines():
        msg = json.loads(line)['value']
        if isinstance(msg, dict) and msg.get('stopReason') not in ('toolUse', None):
            return [part['text'] for part in msg['content'] if part['type'] == 'text'] or [msg.get('errorMessage')]


def add_shell_after_worker(test, root, worker):
    server = test.list_panes(server=True)
    window = next(p['window_id'] for p in server if p['pane_id'] == worker)
    shell = int(test.cli('spawn', '--window-id', str(window), '--cwd', str(root), server=True))
    def same_root_panes():
        return [p['pane_id'] for p in test.list_panes(server=True) if p['workspace'] == 'example'
                and p['left_col'] == 0 and p.get('cwd') and Path(unquote(urlsplit(p['cwd']).path)).resolve() == root]

    wait_for('worker followed by shell at the same checkout root', lambda: same_root_panes() == [worker, shell])


def add_non_checkout_choices(test, root, worker):
    scratch = root / 'scratch'
    scratch.mkdir()
    other = test.root / 'another-project'
    subprocess.run(['git', 'clone', '-q', '--local', str(root), str(other)], env=test.env, check=True)
    window = next(p['window_id'] for p in test.list_panes(server=True) if p['pane_id'] == worker)
    stale = test.root / 'stale-checkout'
    stale.mkdir()
    (stale / '.git').write_text('gitdir: ../missing-worktree-metadata\n')
    for path in (scratch, other, stale):
        shell = int(test.cli('spawn', '--window-id', str(window), '--cwd', str(path), server=True))
        wait_for(f'shell in {path.name}', lambda: any(
            p['pane_id'] == shell and p['workspace'] == 'example' and p.get('cwd')
            and Path(unquote(urlsplit(p['cwd']).path)).resolve() == path for p in test.list_panes(server=True)))
    result = subprocess.check_output(['bernstein', 'targets', 'example'], env={
        **test.env, 'WEZTERM_PANE': str(worker), 'WEZTERM_UNIX_SOCKET': str(test.server_socket)}, text=True)
    test.assertEqual(json.loads(result), {str(root): [worker]})


def check_queued_follow_ups(test, mode, *, assignment_first=False):
    model = configure_model(test, follow_up_mode=mode)
    primary = test.primary_checkout()
    test.start_gui()
    test.open_checkout(primary)
    panes = test.project_tab('main')
    worker = test.checkout_processes(panes, primary)[0][3]
    events = test.root / f'events-{worker}'
    wait_for('worker ready', events.exists)
    prompt(test, panes[0]['pane_id'], 'human question')
    test.assertTrue(model.human_started.wait(5))
    if not assignment_first:
        prompt(test, panes[0]['pane_id'], 'My extra question', submit='\x07')
    _, transcript = ask_coordinator(test, panes[1]['pane_id'])
    wait_for('worker queued assignment', lambda:
             'Bernstein follow-up queued' in test.cli('get-text', '--pane-id', str(worker), server=True))
    if assignment_first:
        prompt(test, panes[0]['pane_id'], 'My extra question', submit='\x07')
    model.release_human.set()
    reply = ' '.join(wait_for('coordinator result', lambda: final_text(transcript)))
    if mode == 'all':
        test.assertTrue(model.mixed_input.is_set(), 'provider never saw both inputs in one request')
        test.assertIn('Answer to both prompts.', events.read_text())
        test.assertIn('no unambiguous reply', reply)
        test.assertNotIn('Answer to both prompts.', transcript.read_text())
    else:
        test.assertFalse(model.mixed_input.is_set())
        history = events.read_text()
        branch = 'Worker reports branch main.'
        human = 'Answer to extra human question.'
        test.assertIn(human, history)
        test.assertIn(branch, history)
        test.assertEqual(history.index(branch) < history.index(human), assignment_first)
        test.assertIn(branch, reply)
        test.assertNotIn(human, transcript.read_text())


def check_assignment_after_left_split(test):
    configure_model(test)
    root = test.primary_checkout()
    test.start_gui()
    test.open_checkout(root)
    panes = test.project_tab('main')
    gui_tab, gui_id, server_tab, worker, pid = test.checkout_processes(panes, root)[0]
    events = test.root / f'events-{worker}'
    wait_for('worker ready', events.exists)
    session = json.loads(events.read_text().splitlines()[0])['id']
    shell = int(test.cli('split-pane', '--left', '--pane-id', str(worker), '--cwd', str(root), server=True))

    def split_visible():
        tab = {p['pane_id']: p for p in test.list_panes(server=True) if p['tab_id'] == server_tab}
        return (tab[worker]['left_col'] > 0 and shell in tab and tab[shell]['left_col'] == 0
                and Path(unquote(urlsplit(tab[shell]['cwd']).path)).resolve() == root)

    wait_for('new shell left of the original worker at its checkout root', split_visible)
    coordinator, transcript = ask_coordinator(test, panes[1]['pane_id'])
    reply = ' '.join(wait_for('coordinator result after split', lambda: final_text(transcript)))
    test.assertIn('Worker reports branch main.', reply)
    test.assertIn(str(root), reply)
    history = [json.loads(line) for line in events.read_text().splitlines()]
    test.assertEqual({entry['id'] for entry in history}, {session})
    test.assertIn('Worker reports branch main.', str(history))
    remote, = [p for p in test.list_panes(server=True) if p['pane_id'] == worker and p['tab_id'] == server_tab]
    test.assertEqual(test.process_id(remote, 'pi'), pid)
    test.assertTrue(any(p['pane_id'] == gui_id and p['tab_id'] == gui_tab for p in test.list_panes()))
    client = test.gui_client()
    test.assertEqual((client.get('workspace'), client.get('focused_pane_id')), ('Bernstein', coordinator))


def check_assignment(test, *, busy=False, ambiguous=False, duplicate_shell=False, scratch_shell=False):
    model = configure_model(test)
    primary = test.primary_checkout()
    test.start_gui()
    selected, panes, first = open_checkouts(test, primary, ambiguous)
    worker = test.checkout_processes(panes, selected)[0]
    events = test.root / f'events-{worker[3]}'
    wait_for('worker session ready', events.exists)
    session = json.loads(events.read_text().splitlines()[0])['id']
    if scratch_shell:
        add_non_checkout_choices(test, selected, worker[3])
    if duplicate_shell:
        add_shell_after_worker(test, selected, worker[3])
    if busy:
        prompt(test, panes[0]['pane_id'], 'human question')
        test.assertTrue(model.human_started.wait(5), 'worker never started its human turn')
    pane, transcript = ask_coordinator(test, panes[1]['pane_id'])
    if ambiguous:
        select_linked(test, pane, first, events)
    if busy:
        wait_for('worker shows the queued assignment during its human turn', lambda:
                 'Bernstein follow-up queued' in test.cli('get-text', '--pane-id', str(worker[3]), server=True))
        model.release_human.set()
    reply = ' '.join(wait_for('ordinary coordinator reply', lambda: final_text(transcript)))
    test.assertIn('example', reply)
    test.assertIn(str(selected), reply)
    if ambiguous:
        test.assertNotIn('bernstein-assignment', first.read_text())
    expected = 'Worker reports branch hh/linked.' if ambiguous else 'Worker reports branch main.'
    test.assertIn(expected, reply)
    history = [json.loads(line) for line in events.read_text().splitlines()]
    test.assertEqual({entry['id'] for entry in history}, {session})
    if busy:
        test.assertNotIn('Reply only to the human question.', reply)
        test.assertLess(str(history).index('Reply only to the human question.'), str(history).index('Report the checkout branch.'))
    test.assertIn('Report the checkout branch.', str(history))
    test.assertIn(expected, str(history))
    client = test.gui_client()
    test.assertEqual((client.get('workspace'), client.get('focused_pane_id')), ('Bernstein', pane))
    current = checkout_roles(test.list_panes(), panes[0]['tab_title'])
    test.assertEqual(test.checkout_processes(current, selected)[0], worker)
