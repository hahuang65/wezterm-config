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

-- WezTerm can deliver the result in a different Lua context from the one that opened the picker.
local selection_event = 'bernstein-picker-selected'
wezterm.on(selection_event, function(_, _, id)
  if not id then return end
  local tab_id = id:match('^tab:(%d+)$')
  if tab_id then
    -- get_tab raises an error if the tab closed while the picker was open.
    local ok, tab = pcall(wezterm.mux.get_tab, tonumber(tab_id))
    local target = ok and tab:window()
    if not target then return end
    tab:activate()
    wezterm.mux.set_active_workspace(target:get_workspace())
    target:gui_window():focus()
    return
  end
  local workspace = id:match('^workspace:(.+)$')
  for _, name in ipairs(wezterm.mux.get_workspace_names()) do
    if name == workspace then wezterm.mux.set_active_workspace(name); return end
  end
end)

return function(window, pane)
  local names, tabs = {}, {}
  for _, win in ipairs(wezterm.mux.all_windows()) do
    local name = win:get_workspace()
    if not tabs[name] then
      tabs[name] = {}
      table.insert(names, name)
    end
    for _, tab in ipairs(win:tabs()) do
      table.insert(tabs[name], {
        id = 'tab:' .. tab:tab_id(), label = '  ' .. name .. ' / ' .. tab_title(tab) .. activity(tab),
      })
    end
  end

  local choices = {}
  table.sort(names)
  for _, name in ipairs(names) do
    table.insert(choices, { id = 'workspace:' .. name, label = name })
    table.sort(tabs[name], function(a, b) return a.label < b.label end)
    for _, row in ipairs(tabs[name]) do table.insert(choices, row) end
  end
  window:perform_action(wezterm.action({ InputSelector = {
    title = 'Switch to workspace or tab', fuzzy = true, choices = choices,
    action = wezterm.action { EmitEvent = selection_event },
  } }), pane)
end
