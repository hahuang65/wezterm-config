local function noop() end
local handlers, workspaces = {}, {}
local active_workspace

package.preload.wezterm = function()
  return {
    action = setmetatable({
      ScrollByPage = function(pages) return { ScrollByPage = pages } end,
      SendString = function(text) return { SendString = text } end,
    }, { __call = function(_, action) return action end }),
    action_callback = function(callback) return callback end,
    config_builder = function() return {} end,
    default_hyperlink_rules = function() return {} end,
    font_with_fallback = noop,
    on = function(name, handler) handlers[name] = handler end,
    mux = {
      get_workspace_names = function() return workspaces end,
      set_active_workspace = function(name) active_workspace = name end,
    },
  }
end

package.preload["local"] = function()
  error("local.lua is not available for this test")
end

local config = dofile(arg[1])
local focus = assert(handlers["user-var-changed"], "bernstein needs a GUI workspace switch handler")
focus(nil, nil, "bernstein_focus", "1")
assert(active_workspace == nil, "the focus request must not create a workspace")
workspaces = { "default", "Bernstein" }
focus(nil, nil, "other", "1")
focus(nil, nil, "bernstein_focus", "other")
assert(active_workspace == nil, "ignore unrelated terminal output")
focus(nil, nil, "bernstein_focus", "1")
assert(active_workspace == "Bernstein", "switch to the workspace created by the shell command")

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
