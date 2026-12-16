local wezterm = require 'wezterm'

local function is_nvim(path)
  return path and path:match('[^/\\]+$') == 'nvim'
end

local function server_rows(command)
  local ok, json = wezterm.run_child_process { 'env', '-u', 'WEZTERM_UNIX_SOCKET', wezterm.executable_dir .. '/wezterm',
    '--skip-config', 'cli', '--prefer-mux', '--no-auto-start', command, '--format', 'json' }
  return ok and wezterm.json_parse(json) or {}
end

local function server_tty(gui)
  -- The GUI's pane ID is not the server's pane ID. Ask for this GUI client's focus on the server.
  local id
  for _, client in ipairs(server_rows('list-clients')) do
    if client.pid == gui then id = client.focused_pane_id; break end
  end
  if not id then return false end
  for _, remote in ipairs(server_rows('list')) do
    if remote.pane_id == id then return remote.tty_name end
  end
end

local directions = { h = 'Left', j = 'Down', k = 'Up', l = 'Right' }

local function foreground(pane)
  local domain, gui = pane:get_domain_name(), wezterm.procinfo.pid()
  local tty
  if domain == 'bernstein-client' or domain == 'unix' then
    tty = server_tty(gui)
    if not tty then return 'blocked' end
  else
    if domain ~= 'local' and not is_nvim(pane:get_foreground_process_name()) then return 'edge' end
    tty = pane:get_tty_name()
    if not tty then return is_nvim(pane:get_foreground_process_name()) and 'forward' or 'edge' end
  end
  -- Ask for the terminal's processes and the GUI's owner in the same ps snapshot.
  local ok, rows = wezterm.run_child_process { 'ps', '-t', tty, '-p', tostring(gui), '-o', 'pid=,uid=,stat=,comm=' }
  if not ok then return 'blocked' end
  local owner, editor_owner, editor_pid
  for pid, uid, status, command in rows:gmatch('(%d+)%s+(%d+)%s+(%S+)%s+([^\r\n]+)') do
    if tonumber(pid) == gui then owner = uid
    elseif status:find('+', 1, true) and is_nvim(command) then
      -- A pipeline can have several foreground members. Do not guess between two editors.
      if editor_pid then return 'forward' end
      editor_owner, editor_pid = uid, tonumber(pid)
    end
  end
  if not editor_pid then return 'edge' end
  if owner ~= editor_owner then return 'forward' end
  local path = wezterm.procinfo.executable_path_for_pid(editor_pid)
  if not (path and path:sub(1, 1) == '/' and is_nvim(path)) then return 'forward' end
  return 'editor', editor_pid, path
end

local function navigate(window, pane, key)
  local route, pid, executable = foreground(pane)
  if route ~= 'editor' then return route end
  if not window:is_focused() or window:active_pane():pane_id() ~= pane:pane_id() then return 'blocked' end
  local helper = assert(package.searchpath('nvim_rpc', package.path))
  local ok, reply = wezterm.run_child_process { 'env', '-u', 'NVIM_LISTEN_ADDRESS', executable,
    '-u', 'NONE', '-i', 'NONE', '-l', helper, tostring(pid), key }
  return ok and reply:match('^%s*(%a+)%s*$') or 'blocked'
end

return function(keys, focus_workspace)
  table.insert(keys, { key = 'b', mods = 'ALT|CTRL', action = wezterm.action_callback(function(window, pane)
    -- GUI children do not inherit the active pane's environment. Run the launcher, not shell input.
    local launcher = wezterm.home_dir .. '/.config/wezterm/bernstein-bin'
    local ok, _, err = wezterm.run_child_process { '/usr/bin/env', 'WEZTERM_PANE=' .. pane:pane_id(),
      'PATH=' .. wezterm.executable_dir .. ':' .. (os.getenv('PATH') or '/usr/bin:/bin'), launcher }
    if not ok then
      window:toast_notification('Bernstein', err ~= '' and err or 'Could not start Bernstein. Run ./install.sh.')
      return
    end
    focus_workspace(window, pane, 'bernstein_focus', '1')
  end) })
  for key, direction in pairs(directions) do
    local move = wezterm.action { ActivatePaneDirection = direction }
    local send = wezterm.action.SendString(string.format('\027[%d;7u', key:byte()))
    -- WezTerm may dispatch this binding in a different Lua context from the one that built it.
    local event = 'bernstein-navigate-' .. key
    table.insert(keys, { key = key, mods = 'ALT|CTRL', action = wezterm.action { EmitEvent = event } })
    wezterm.on(event, function(window, pane)
      local reply = navigate(window, pane, key)
      if reply ~= 'edge' and reply ~= 'forward' then return end
      if window:is_focused() and window:active_pane():pane_id() == pane:pane_id() then
        window:perform_action(reply == 'edge' and move or send, pane)
      end
    end)
  end
end
