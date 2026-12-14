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
    config_builder = function() return {} end,
    default_hyperlink_rules = function() return {} end,
    font_with_fallback = noop,
    on = function(name, handler) handlers[name] = handler end,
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
  return { window('Bernstein', 1, 'main'), window('wezterm', 2, 'main'), window('wezterm', 3, 'bernstein-roundtrip') }
end
active_workspace = 'Bernstein'
local selector
picker({ perform_action = function(_, action) selector = action.InputSelector end }, {})
assert(selector and selector.fuzzy, 'search open workspaces and tabs with fuzzy matching')
local choices = {}
for _, choice in ipairs(selector.choices) do choices[choice.label] = choice.id end
assert(choices.wezterm and choices['wezterm / main'], 'search by workspace name as well as tab title')
assert(choices['wezterm / bernstein-roundtrip'] and #selector.choices == 5, 'list tabs from both project windows')
selector.action(nil, nil, nil)
assert(active_workspace == 'Bernstein', 'cancel must leave the active workspace alone')
selector.action(nil, nil, choices.wezterm, 'wezterm')
assert(active_workspace == 'wezterm', 'choose a workspace without choosing a tab')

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
