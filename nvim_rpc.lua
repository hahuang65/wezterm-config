-- One-shot client, run with nvim -u NONE -i NONE -l. Nothing is installed in the editor.
local pid, key = tonumber(arg[1]), arg[2]
assert(pid and pid > 0 and pid == math.floor(pid) and key and key:match('^[hjkl]$'))
local uv = vim.uv or vim.loop
local deadline = uv.hrtime() + 1e9

local function run(argv)
  local ms = math.min(400, math.floor((deadline - uv.hrtime()) / 1e6))
  if ms < 1 then return nil end
  local ok, result = pcall(function() return vim.system(argv, { text = true, timeout = ms }):wait(ms) end)
  if ok and result.code == 0 and #result.stdout <= 65536 then return result.stdout end
end

-- Verify the responding editor in the same RPC that moves the window. A TUI can have an embedded child.
local movement = [[(function()
  local pid, key = _A[1], _A[2]
  local uv = vim.uv or vim.loop
  if vim.fn.getpid() ~= pid and not (uv.os_getppid() == pid and vim.tbl_contains(vim.v.argv, "--embed")) then
    return "wrong_pid"
  end
  local mode = vim.api.nvim_get_mode().mode
  if mode ~= "n" and mode ~= "nt" and mode ~= "t" then return "forward" end
  if vim.fn.getcmdwintype() ~= "" then return "blocked" end
  if mode == "t" then vim.cmd("stopinsert") end
  local before = vim.api.nvim_get_current_win()
  if not pcall(vim.cmd, "wincmd " .. key) then return "blocked" end
  return vim.api.nvim_get_current_win() == before and "edge" or "moved"
end)()]]

local function owned_socket(path)
  if path:sub(1, 1) ~= '/' or path:find('%c') then return false end
  local stat = uv.fs_lstat(path)
  return stat and stat.type == 'socket' and stat.uid == uv.getuid()
end

local function navigate()
  local pids = { tostring(pid) }
  local children = run({ 'pgrep', '-P', tostring(pid), '-u', tostring(uv.getuid()), '-x', 'nvim' }) or ''
  for child in children:gmatch('%d+') do
    if #pids >= 5 then break end
    table.insert(pids, child)
  end
  local names = run({ 'lsof', '-nP', '-a', '-p', table.concat(pids, ','), '-U', '-Fn' }) or ''
  local expression = ("luaeval('%s', [%d, '%s'])"):format(movement:gsub('\n', ' '), pid, key)
  local seen, count = {}, 0
  for path in names:gmatch('\nn([^\n]+)') do
    if not owned_socket(path) then path = path:gsub(' type=STREAM.*$', '') end
    if not seen[path] and owned_socket(path) then
      seen[path], count = true, count + 1
      local reply = run({ vim.v.progpath, '--server', path, '--remote-expr', expression })
      -- An unconfirmed request may already have moved a window. Never repeat or forward it.
      if not reply then return 'blocked' end
      reply = vim.trim(reply)
      if reply ~= 'wrong_pid' then return reply end
      if count >= 8 then break end
    end
  end
  return 'forward'
end

io.stdout:write(navigate(), '\n')
