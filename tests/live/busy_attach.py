"""Exercise GUI input and rendering after attaching to a populated local mux."""
from observations import wait_for


def check_busy_attach(test):
    test.start_gui()
    # Build the server-owned workspace without sending a focus request to this GUI.
    test.type_command('bernstein >/dev/null && touch "$HOME/created"')
    home = test.root / 'home'
    wait_for('detached coordinator created', (home / 'created').exists)
    original = sorted((p for p in test.list_panes(server=True) if p['workspace'] == 'Bernstein'),
                      key=lambda p: p['left_col'])
    shell_pid = test.process_id(original[1], 'bash')
    # A populated mux sends updates for many panes while the client is requesting their contents.
    for i in range(6):
        pane = test.cli('spawn', '--new-window', '--workspace', f'background-{i}', server=True).strip()
        for side in ('--right', '--bottom'):
            test.cli('split-pane', '--pane-id', pane, side, server=True)
    test.wait_workspace('default')
    test.type_command('bernstein')
    test.wait_workspace('Bernstein')
    _, shell = test.gui_layout()
    test.type_command('echo $$ > "$HOME/attached-pid"; printf "attached:%s\\n" "$$"', shell['pane_id'])
    pidfile = home / 'attached-pid'
    wait_for('input reached existing shell through GUI', lambda: pidfile.exists() and pidfile.read_text().strip())
    test.assertEqual(int(pidfile.read_text()), shell_pid)
    wait_for('shell reply visible through GUI', lambda: f'attached:{shell_pid}' in
             test.cli('get-text', '--pane-id', str(shell['pane_id'])))
