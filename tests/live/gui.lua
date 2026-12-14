-- Load the actual config. The test driver only supplies GUI actions a human would take.
local wezterm = require 'wezterm'
local source = assert(os.getenv('BERNSTEIN_TEST_CONFIG'))
package.path = source:match('^(.*/)') .. '?.lua;' .. package.path
local config = dofile(source)
local request = assert(os.getenv('BERNSTEIN_TEST_DIR')) .. '/gui-action'
-- Capture picker rows on request from a disposable shell without relying on GUI repaint timing.
wezterm.on('user-var-changed', function(_, pane, name)
  if name ~= 'test_picker_labels' then return end
  require('tab_picker')({ perform_action = function(_, selector)
    local file = assert(io.open(request .. '.tmp-labels', 'w'))
    for _, choice in ipairs(selector.InputSelector.choices) do file:write(choice.label, '\n') end
    file:close()
    os.rename(request .. '.tmp-labels', request .. '.labels')
  end }, pane)
end)
local picker_window, picker_pane
wezterm.on('update-status', function(window, pane)
  local f = io.open(request)
  if not f then return end
  local action = f:read('*l')
  f:close()
  if action == 'open-picker' and wezterm.mux.get_active_workspace() == 'Bernstein' then
    for _, key in ipairs(config.keys) do
      if key.mods == 'SUPER' and key.key == 'p' then
        os.remove(request)
        picker_window, picker_pane = window:window_id(), pane:pane_id()
        window:perform_action(key.action, pane)
        return
      end
    end
  elseif action == 'select-main' and window:window_id() == picker_window and pane:pane_id() ~= picker_pane then
    -- Drive the selector overlay, never the shell or Pi pane underneath it.
    os.remove(request)
    for key in ('main'):gmatch('.') do window:perform_action(wezterm.action.SendKey { key = key }, pane) end
    window:perform_action(wezterm.action.SendKey { key = 'Enter' }, pane)
  elseif action == 'default' or action == 'quit' then
    os.remove(request)
    if action == 'default' then
      wezterm.mux.set_active_workspace('default')
    else
      window:perform_action(wezterm.action.QuitApplication, pane)
    end
  end
end)
return config
