"""Exercise the configured key actions in an actual GUI and local mux."""
from pathlib import Path
import shlex
import shutil
import subprocess

from install_config import install_in_test_home
from observations import ReadinessTimeout, require_frontmost, wait_for


def press(test, pane, key):
    ack = test.root / 'gui-action.navigation'
    tmp = ack.with_suffix('.tmp')
    tmp.write_text(f'{pane} {key}')
    tmp.replace(ack)
    try:
        wait_for(f'GUI dispatched Ctrl+Alt+{key}', lambda: not ack.exists())
    except ReadinessTimeout:
        require_frontmost(test.app.pid)
        raise


def focused(test, pane):
    wait_for(f'pane {pane} focused', lambda: test.gui_client().get('focused_pane_id') == pane)


def start_navigation_gui(test, *, gui_path=None):
    install_in_test_home(Path(__file__).resolve().parents[2], test.env)
    test.env['BERNSTEIN_TEST_NAVIGATION'] = '1'
    test.start_gui(gui_path=gui_path)


def obsolete_bernstein_path(test):
    obsolete = test.root / 'old-bin'
    obsolete.mkdir()
    (obsolete / 'bernstein').symlink_to('/usr/bin/false')
    return f"{obsolete}:{test.env['PATH']}"


def check_jump(test):
    start_navigation_gui(test, gui_path=obsolete_bernstein_path(test))
    press(test, test.origin, 'b')
    test.wait_workspace('Bernstein')
    left, shell = test.gui_layout()
    focused(test, left['pane_id'])
    identity = test.identity()
    test.select_invoking_shell(shell['pane_id'])
    press(test, shell['pane_id'], 'b')
    focused(test, left['pane_id'])
    test.assertEqual(test.identity(), identity)


def check_unclean_editor_exit(test):
    start_navigation_gui(test)
    press(test, test.origin, 'b')
    test.wait_workspace('Bernstein')
    left, shell = (p['pane_id'] for p in test.gui_layout())
    test.select_invoking_shell(shell)
    socket = test.root / 'split.sock'
    # Neovim reads the pipe but does not lead the terminal's foreground process group.
    test.type_command(f'printf "hello\\n" | nvim -u NONE -i NONE --noplugin --listen {socket} '
                      f'-c "rightbelow vsplit" -; touch {test.root}/back-in-shell', shell)
    wait_for('editor listening in coordinator shell', socket.is_socket)
    view = lambda expr: subprocess.check_output(['nvim', '--server', str(socket), '--remote-expr', expr],
                                                 env=test.env, text=True, timeout=4).strip()
    wait_for('editor split to the left', lambda: view("winnr('h') != winnr()") == '1')
    tty = next(p['tty_name'] for p in test.list_panes(server=True)
               if p['workspace'] == 'Bernstein' and p['left_col'] > 0)
    rows = subprocess.check_output(['ps', '-t', tty, '-o', 'pid=,pgid=,stat=,ucomm='], text=True)
    test.assertTrue(any(pid != group and '+' in status and name == 'nvim'
                        for pid, group, status, name in (line.strip().split(maxsplit=3) for line in rows.splitlines())), rows)
    press(test, shell, 'h')
    wait_for('moved to left split', lambda: view("winnr('h') == winnr()") == '1')
    press(test, shell, 'h')
    focused(test, left)
    press(test, left, 'l')
    focused(test, shell)
    press(test, shell, 'l')
    wait_for('back in right split before exit', lambda: view("winnr('h') != winnr()") == '1')
    subprocess.run(['nvim', '--server', str(socket), '--remote-send', ':noautocmd qall!<CR>'],
                   env=test.env, timeout=4, check=True)
    wait_for('shell resumed without editor cleanup', (test.root / 'back-in-shell').exists)
    press(test, shell, 'h')
    focused(test, left)


def check_mode_passthrough(test, editor, nvim):
    window = nvim('--remote-expr', 'win_getid()')
    # Use disposable editor mappings to distinguish actual key delivery from doing nothing.
    for mode, enter, mapping in [('i', 'i', 'inoremap'), ('v', 'v', 'xnoremap')]:
        nvim('--remote-expr', f"execute('{mapping} <C-M-j> <Cmd>let g:nav_seen=1<CR>')")
        nvim('--remote-expr', "execute('let g:nav_seen=0')")
        nvim('--remote-send', enter)
        wait_for(f'editor mode {mode}', lambda: nvim('--remote-expr', 'mode()') == mode)
        press(test, editor, 'j')
        wait_for(f'existing {mode} mapping received Ctrl+Alt+j', lambda: nvim('--remote-expr', 'g:nav_seen') == '1')
        test.assertEqual(nvim('--remote-expr', 'win_getid()'), window)
        focused(test, editor)
        nvim('--remote-send', '<Esc>')
        wait_for('editor normal mode', lambda: nvim('--remote-expr', 'mode()') == 'n')


def check_editor_navigation(test):
    socket = test.root / 'editor.sock'
    test.env['NVIM_LISTEN_ADDRESS'] = str(socket)
    # A Dock-launched GUI need not inherit the interactive shell's PATH.
    gui_path = '/usr/bin:/bin:/usr/sbin:/sbin'
    test.assertIsNone(shutil.which('wezterm', path=gui_path))
    start_navigation_gui(test, gui_path=gui_path)
    test.type_command('export PATH=' + shlex.quote(test.env['PATH']))
    test.open_checkout(test.primary_checkout())
    _, shell, editor = test.project_tab('main')
    shell, editor = shell['pane_id'], editor['pane_id']
    test.select_invoking_shell(shell)
    press(test, shell, 'j')
    focused(test, editor)
    wait_for('Neovim RPC available', socket.is_socket)

    def nvim(*args):
        return subprocess.check_output(['nvim', '--server', str(socket), *args], env=test.env,
                                       text=True, timeout=4).strip()

    nvim('--remote-send', ':aboveleft split<CR>')
    wait_for('upper editor split', lambda: nvim('--remote-expr', "winnr('$') == 2 && winnr() == 1") == '1')
    check_mode_passthrough(test, editor, nvim)
    nvim('--remote-send', 'q:')
    wait_for('command-history window', lambda: nvim('--remote-expr', 'getcmdwintype()') == ':')
    check_mode_passthrough(test, editor, nvim)
    nvim('--remote-send', ':q<CR>')
    wait_for('back in editor split', lambda: not nvim('--remote-expr', 'getcmdwintype()'))
    press(test, editor, 'j')
    wait_for('lower editor split', lambda: nvim('--remote-expr', 'winnr()') == '2')
    focused(test, editor)
    nvim('--remote-send', ':terminal<CR>i')
    wait_for('Neovim terminal input mode', lambda: nvim('--remote-expr', 'mode()') == 't')
    press(test, editor, 'k')
    wait_for('back to upper editor split', lambda: nvim('--remote-expr', 'winnr()') == '1')
    press(test, editor, 'k')
    focused(test, shell)
