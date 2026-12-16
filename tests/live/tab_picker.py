"""Select a checkout tab through WezTerm's native fuzzy selector."""
from assignment_case import ask_coordinator, final_text, prompt
from assignment_model import configure_model
from observations import wait_for


def check_tab_picker(test):
    test.env['BERNSTEIN_TEST_PICKER'] = '1'
    primary = test.primary_checkout()
    test.start_gui()
    test.open_checkout(primary)
    original = test.checkout_processes(test.project_tab('main'), primary)

    # Leave the project on a different tab so a workspace-only switch cannot pass.
    window = next(p['window_id'] for p in test.list_panes(server=True) if p['workspace'] == 'example')
    scratch = test.cli('spawn', '--window-id', str(window), '--cwd', str(primary), server=True).strip()
    test.cli('set-tab-title', '--pane-id', scratch, '--', 'scratch', server=True)
    shell = wait_for('scratch tab in GUI', lambda: next((p for p in test.list_panes()
                     if p['workspace'] == 'example' and p['tab_title'] == 'scratch'), None))
    test.select_invoking_shell(shell['pane_id'])
    test.type_command('bernstein', shell['pane_id'])
    test.wait_workspace('Bernstein')

    def server_ids():
        return {(p['tab_id'], p['pane_id']) for p in test.list_panes(server=True)}

    before = server_ids()
    coordinator = test.gui_layout()[0]
    def selector_pane():
        client = test.gui_client()
        pane = client.get('focused_pane_id')
        if client.get('workspace') != 'Bernstein' or pane is None or pane in normal_panes:
            return None
        screen = test.cli('get-text', '--pane-id', str(pane))
        if 'Fuzzy matching:' in screen and 'example / main' in screen:
            return pane

    normal_panes = {p['pane_id'] for p in test.list_panes()}
    test.action(f"open-picker {coordinator['window_id']} {coordinator['pane_id']}")
    overlay = wait_for('focused native selector listing example / main', selector_pane)
    test.action(f"select-main {coordinator['window_id']} {overlay}")
    test.assertEqual(test.checkout_processes(test.project_tab('main'), primary), original)
    test.assertEqual(server_ids(), before)


def picker_labels(test, shell):
    result = test.root / 'gui-action.labels'
    result.unlink(missing_ok=True)
    test.type_command(r"printf '\033]1337;SetUserVar=test_picker_labels=MQ==\007'", shell)
    wait_for('GUI captured picker labels', result.exists)
    return result.read_text().splitlines()


def check_picker_activity(test):
    model = configure_model(test)
    primary = test.primary_checkout()
    test.start_gui()
    test.open_checkout(primary)
    panes = test.project_tab('main')
    worker = test.checkout_processes(panes, primary)[0][3]
    events = test.root / f'events-{worker}'
    wait_for('worker ready', events.exists)

    shell = panes[1]['pane_id']
    rows = picker_labels(test, shell)
    test.assertEqual(rows[rows.index('example') + 1], '  example / main')
    prompt(test, panes[0]['pane_id'], 'human question')
    try:
        test.assertTrue(model.human_started.wait(5), 'worker did not start the request')
        test.select_invoking_shell(shell)
        test.assertIn('  example / main  ● working', picker_labels(test, shell))
    finally:
        model.release_human.set()
    wait_for('worker settled', lambda: '"settled"' in events.read_text())
    test.assertIn('  example / main', picker_labels(test, shell))

    model.release_assignment.clear()
    try:
        _, transcript = ask_coordinator(test, panes[1]['pane_id'])
        test.assertTrue(model.assignment_started.wait(5), 'worker did not start the assignment')
        coordinator_shell = test.gui_layout()[1]['pane_id']
        busy = [label for label in picker_labels(test, coordinator_shell) if label.endswith('  ● working')]
        test.assertEqual(len(busy), 2, busy)
        test.assertIn('  example / main  ● working', busy)
        test.assertTrue(any(label.startswith('  Bernstein / ') for label in busy), busy)
    finally:
        model.release_assignment.set()
    wait_for('coordinator answered', lambda: final_text(transcript))
    wait_for('coordinator settled', lambda: '"settled"' in transcript.read_text())
    test.assertFalse(any(label.endswith('  ● working') for label in picker_labels(test, coordinator_shell)))
