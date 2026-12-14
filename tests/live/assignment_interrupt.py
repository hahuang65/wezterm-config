"""Stopping a coordinator wait must not grant another worker the outstanding slot."""
import json
import subprocess

from assignment_case import ask_coordinator, prompt
from assignment_model import configure_model
from observations import wait_for


def records(path):
    return [json.loads(line)['value'] for line in path.read_text().splitlines()]


def ask_again(test, pane, transcript, text):
    start = len(records(transcript))
    prompt(test, pane, text)
    wait_for('new coordinator turn settled', lambda: 'settled' in records(transcript)[start:])
    return [part['text'] for msg in records(transcript)[start:] if isinstance(msg, dict)
            and msg.get('stopReason') == 'stop' for part in msg['content'] if part['type'] == 'text']


def finish_with_overlapping_input(test, model, first_pane, first_events, pane, transcript):
    model.release_assignment.clear()
    model.release_overlap.clear()
    model.release_human.set()
    test.assertTrue(model.assignment_started.wait(5), 'worker never started its assignment')
    prompt(test, first_pane, 'One more question')
    model.release_assignment.set()
    test.assertTrue(model.overlap_started.wait(5), 'worker never processed overlapping input')
    blocked = ask_again(test, pane, transcript, 'Try other now.')
    test.assertIn('outstanding assignment', str(blocked))
    model.release_overlap.set()
    wait_for('first worker settled', lambda: 'settled' in records(first_events))


def check_interrupted_assignment(test):
    model = configure_model(test)
    primary = test.primary_checkout()
    other = test.root / 'other'
    subprocess.run(['git', 'clone', '-q', '--local', str(primary), str(other)], env=test.env, check=True)
    test.start_gui()
    test.open_checkout(primary)
    first = test.project_tab('main')
    worker_id = test.checkout_processes(first, primary)[0][3]
    first_events = test.root / f'events-{worker_id}'
    wait_for('first worker ready', first_events.exists)
    test.open_checkout(other, first[1]['pane_id'])
    test.wait_workspace('other')
    second, = [p for p in test.list_panes(server=True) if p['workspace'] == 'other' and not p['left_col']]
    second_events = test.root / f'events-{second["pane_id"]}'
    wait_for('second worker ready', second_events.exists)
    shell, = [p for p in test.list_panes() if p['workspace'] == 'other' and p['left_col'] and not p['top_row']]

    prompt(test, first[0]['pane_id'], 'human question')
    test.assertTrue(model.human_started.wait(5), 'first worker did not start the human turn')
    pane, transcript = ask_coordinator(test, shell['pane_id'])
    wait_for('first worker accepted the follow-up', lambda:
             'Bernstein follow-up queued' in test.cli('get-text', '--pane-id', str(worker_id), server=True))
    test.cli('send-text', '--no-paste', '--pane-id', str(pane), '--', '\x1b')
    wait_for('Escape ended the coordinator wait', lambda: 'aborted' in records(transcript))
    blocked = ask_again(test, pane, transcript, 'Ask other now.')
    test.assertIn('outstanding assignment', str(blocked))
    test.assertNotIn('bernstein-assignment', second_events.read_text())
    test.assertNotIn('settled', records(first_events))

    finish_with_overlapping_input(test, model, first[0]['pane_id'], first_events, pane, transcript)
    reply = ask_again(test, pane, transcript, 'Ask other again.')
    test.assertIn(str(other), str(reply))
    test.assertIn('Worker reports branch main.', str(reply))
    test.assertEqual(sum(isinstance(m, dict) and m.get('customType') == 'bernstein-assignment'
                         for m in records(second_events)), 1)
