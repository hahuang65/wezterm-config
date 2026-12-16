local function noop() end
local handlers, workspaces = {}, {}
local active_workspace
local server_workspaces = {}
local attachments, switches = 0, 0
local attached = false

package.preload.wezterm = function()
  return {
    action = setmetatable({
      ScrollByPage = function(pages) return { ScrollByPage = pages } end,
      SendString = function(text) return { SendString = text } end,
    }, { __call = function(_, action) return action end }),
    action_callback = function(callback) return callback end,
    config_dir = arg[1]:match('^(.*)/') or '.',
    executable_dir = '/Applications/WezTerm.app/Contents/MacOS',
    home_dir = '/test home',
    config_builder = function() return {} end,
    default_hyperlink_rules = function() return {} end,
    font_with_fallback = noop,
    on = function(name, handler)
      local previous = handlers[name]
      handlers[name] = function(...)
        if previous then previous(...) end
        handler(...)
      end
    end,
    gui = {},
    mux = {
      get_domain = function(name)
        assert(name == "bernstein-client")
        return {
          state = function() return attached and "Attached" or "Detached" end,
          attach = function()
            attachments = attachments + 1
            attached = true
            workspaces = server_workspaces
          end,
        }
      end,
      get_workspace_names = function() return workspaces end,
      get_active_workspace = function() return active_workspace end,
      set_active_workspace = function(name)
        switches = switches + 1
        active_workspace = name
      end,
    },
  }
end

package.preload["local"] = function()
  error("local.lua is not available for this test")
end

local config = dofile(arg[1])
assert(config.enable_tab_bar == false, 'hide the tab bar regardless of tab count')
local focus = assert(handlers["user-var-changed"], "bernstein needs a GUI workspace switch handler")
assert(attachments == 0, "ordinary startup must not attach to the server")
server_workspaces = { "default", "Bernstein" }
focus(nil, nil, "other", "1")
focus(nil, nil, "bernstein_focus", "other")
assert(attachments == 0 and active_workspace == nil, "ignore unrelated terminal output")
focus(nil, nil, "bernstein_focus", "1")
assert(active_workspace == "Bernstein", "attach to the server before switching to its workspace")
server_workspaces = { "default", "Bernstein", "example" }
focus(nil, nil, "bernstein_project", "example")
assert(active_workspace == "example", "switch to the existing project workspace")
local prior_attachments, prior_switches = attachments, switches
focus(nil, nil, "bernstein_project", "example")
assert(attachments == prior_attachments and switches == prior_switches,
  "an attached GUI already showing the project must leave pane selection alone")
attached = false
focus(nil, nil, "bernstein_project", "example")
assert(attached and active_workspace == "example", "the same workspace name must not skip a cold attach")
assert(config.unix_domains[1].name == "unix" and not config.unix_domains[1].no_serve_automatically,
  "keep normal explicit WezTerm connections available")
assert(config.unix_domains[2].no_serve_automatically, "terminal output must not start a server")

-- The live test selects a tab. Here verify what a workspace search can match.
local picker
for _, key in ipairs(config.keys) do
  if key.mods == 'SUPER' and key.key == 'p' then picker = key.action end
end
assert(picker, 'Cmd+P should open the workspace and tab picker')
require('wezterm').mux.all_windows = function()
  local function window(name, id, title)
    local tab = { tab_id = function() return id end, get_title = function() return title end,
      panes = function() return {} end }
    return { get_workspace = function() return name end, tabs = function() return { tab } end }
  end
  return { window('wezterm', 2, 'main'), window('wezterm !', 4, 'main'), window('Bernstein', 1, 'main'),
    window('wezterm', 3, 'bernstein-roundtrip') }
end
active_workspace = 'Bernstein'
local selector
picker({ perform_action = function(_, action) selector = action.InputSelector end }, {})
assert(selector and selector.fuzzy, 'search open workspaces and tabs with fuzzy matching')
local choices, labels = {}, {}
for _, choice in ipairs(selector.choices) do
  choices[choice.label] = choice.id
  table.insert(labels, choice.label)
end
assert(table.concat(labels, '\n') == table.concat({
  'Bernstein', '  Bernstein / main',
  'wezterm', '  wezterm / bernstein-roundtrip', '  wezterm / main',
  'wezterm !', '  wezterm ! / main',
}, '\n'), 'group all windows of each workspace under one heading, even with overlapping workspace names')
-- Deliver the selection in a fresh config context that never opened the picker.
handlers = {}
package.loaded.tab_picker = nil
require('tab_picker')
local event = type(selector.action) == 'table' and selector.action.EmitEvent
local select_row = assert(handlers[event], 'picker selection must work in a fresh Lua context')
local activated, focused_tab
require('wezterm').mux.get_tab = function(id)
  assert(id == 2, 'tab already closed')
  return { activate = function() activated = id end, window = function() return {
    get_workspace = function() return 'wezterm' end,
    gui_window = function() return { focus = function() focused_tab = id end } end,
  } end }
end
select_row(nil, nil, nil)
select_row(nil, nil, choices['  wezterm / bernstein-roundtrip']) -- Closed since the picker opened.
assert(active_workspace == 'Bernstein' and not activated, 'cancel and closed tabs must leave focus alone')
select_row(nil, nil, choices['  wezterm / main'])
assert(active_workspace == 'wezterm' and activated == 2 and focused_tab == 2, 'activate the selected tab by ID')
active_workspace = 'Bernstein'
workspaces = { 'Bernstein', 'wezterm' }
select_row(nil, nil, choices.wezterm, 'wezterm')
assert(active_workspace == 'wezterm', 'choose a workspace without choosing a tab')

local function ctrl_alt(letter)
  for _, binding in ipairs(config.keys) do
    if binding.mods == 'ALT|CTRL' and binding.key == letter then
      local action = binding.action
      if type(action) == 'table' then return assert(handlers[action.EmitEvent], 'missing key event handler') end
      return action
    end
  end
  error('missing Ctrl+Alt+' .. letter)
end

-- A GUI shortcut must not inject a shell command into the active program.
local invoked
require('wezterm').run_child_process = function(args) invoked = args; return true, '', '' end
active_workspace = 'example'
ctrl_alt('b')({}, { pane_id = function() return 42 end })
assert(invoked[#invoked] == '/test home/.config/wezterm/bernstein-bin' and active_workspace == 'Bernstein',
  'open or reuse the coordinator before switching the GUI')

-- Dispatch the configured directional bindings against handlers registered by a fresh load.
handlers = {}
package.loaded.pane_navigation = nil
require('pane_navigation')({}, focus)
require('wezterm').procinfo = { pid = function() return 7 end,
  executable_path_for_pid = function() return '/bin/nvim' end }
for key, direction in pairs({ h = 'Left', j = 'Down', k = 'Up', l = 'Right' }) do
  local function route(process, ok, reply)
    local result, calls = nil, 0
    local pane = { get_domain_name = function() return 'local' end, pane_id = function() return 1 end,
      get_foreground_process_name = function() return process end,
      get_tty_name = function() return '/dev/ttys001' end }
    require('wezterm').run_child_process = function(args)
      if args[1] == 'ps' then return true, '7 501 S /bin/wezterm-gui\n123 501 S+ ' .. process .. '\n', '' end
      assert(args[#args - 1] == '123' and args[#args] == key)
      calls = calls + 1
      return ok, reply, ''
    end
    ctrl_alt(key)({ perform_action = function(_, action) result = action end, active_pane = function() return pane end,
      is_focused = function() return true end }, pane)
    assert(calls == (process == '/bin/nvim' and 1 or 0), 'no RPC for shells and no retries for editors')
    return result
  end
  assert(route('/bin/bash').ActivatePaneDirection == direction, 'move from a shell to its neighbor')
  assert(route('/bin/nvim', true, 'edge\n').ActivatePaneDirection == direction, 'move past a confirmed edge')
  assert(route('/bin/nvim', true, 'forward\n').SendString == string.format('\027[%d;7u', key:byte()), 'preserve editor mappings')
  assert(not route('/bin/nvim', true, 'moved\n'), 'do not repeat a successful editor move')
  assert(not route('/bin/nvim', false, ''), 'an uncertain RPC must not replay the key or move pane focus')
end

local escape = string.char(27)

for _, example in ipairs({
  { key = "U", scroll = -0.5, sequence = escape .. "[117;6u" },
  { key = "D", scroll = 0.5, sequence = escape .. "[100;6u" },
}) do
  local action
  for _, binding in ipairs(config.keys) do
    if binding.key == example.key and binding.mods == "SHIFT|CTRL" then
      action = binding.action
      break
    end
  end

  local shortcut = "Ctrl+Shift+" .. example.key
  assert(type(action) == "function", shortcut .. " should route based on the pane's screen")

  local function press(alt_screen)
    local performed
    local count = 0
    local pane = { is_alt_screen_active = function() return alt_screen end }
    local window = { perform_action = function(_, result, target)
      assert(target == pane, shortcut .. " should act on the current pane")
      performed = result
      count = count + 1
    end }
    action(window, pane)
    assert(count == 1, shortcut .. " should perform exactly one action")
    return performed
  end

  assert(press(false).ScrollByPage == example.scroll, shortcut .. " should scroll on the normal screen")
  assert(press(true).SendString == example.sequence, shortcut .. " should send CSI u on the alternate screen")
end
