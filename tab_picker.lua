local wezterm = require('wezterm')

local function tab_title(tab)
  local title = tab:get_title()
  if title ~= '' then return title end
  local pane = tab:active_pane()
  return pane and pane:get_title() or ('Tab ' .. tab:tab_id())
end

local function activity(tab)
  for _, pane in ipairs(tab:panes()) do
    if pane:get_user_vars().bernstein_activity == 'working' then return '  ● working' end
  end
  return ''
end

return function(window, pane)
  local choices, workspaces, tabs = {}, {}, {}
  for _, win in ipairs(wezterm.mux.all_windows()) do
    local name = win:get_workspace()
    local workspace_id = 'workspace:' .. name
    if not workspaces[workspace_id] then
      workspaces[workspace_id] = name
      table.insert(choices, { id = workspace_id, label = name })
    end
    for _, tab in ipairs(win:tabs()) do
      local id = 'tab:' .. tab:tab_id()
      tabs[id] = tab
      table.insert(choices, { id = id, label = name .. ' / ' .. tab_title(tab) .. activity(tab) })
    end
  end
  table.sort(choices, function(a, b) return a.label < b.label end)
  window:perform_action(wezterm.action({ InputSelector = {
    title = 'Switch to workspace or tab', fuzzy = true, choices = choices,
    action = wezterm.action_callback(function(_, _, id)
      if not id then return end
      local tab = tabs[id]
      if tab then
        local target = tab:window()
        if not target then return end -- The tab closed while the picker was open.
        tab:activate()
        wezterm.mux.set_active_workspace(target:get_workspace())
        target:gui_window():focus()
      elseif workspaces[id] then
        wezterm.mux.set_active_workspace(workspaces[id])
      end
    end),
  } }), pane)
end
