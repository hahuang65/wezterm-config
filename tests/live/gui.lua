-- Load the actual config. The test driver only supplies GUI actions a human would take.
local wezterm = require 'wezterm'
local config = dofile(assert(os.getenv('BERNSTEIN_TEST_CONFIG')))
local request = assert(os.getenv('BERNSTEIN_TEST_DIR')) .. '/gui-action'
wezterm.on('update-status', function(window, pane)
  local f = io.open(request)
  if not f then return end
  local action = f:read('*l')
  f:close()
  if action == 'default' or action == 'quit' then
    os.remove(request)
    if action == 'default' then
      wezterm.mux.set_active_workspace('default')
    else
      window:perform_action(wezterm.action.QuitApplication, pane)
    end
  end
end)
return config
