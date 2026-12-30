-- bridge.lua - live link between MAME and the agent (agent/play.py).
--
-- Every VC2_EVERY-th frame goes out as raw BGRA; the newest command comes in.
-- The game is never paused: if the agent is slow, the game simply moves on.
--
--   $VC2_IPC/frame   "<frame> <width> <height> <speed%>\n" + pixels (atomic rename)
--   $VC2_IPC/cmd     "<seq> <x> <y> <shots> <reload>"      (atomic rename; reload 2 = coin + START)
--   $VC2_IPC/log     one line per input the cabinet really received
--
-- With VC2_REPLAY=<old log> it first repeats that run's inputs at full speed up to frame VC2_REPLAY_TO,
-- then goes live. (MAME cannot save states for this board, so this is how to get back to a late scene.)
local IPC = os.getenv("VC2_IPC") or error("VC2_IPC not set")
local EVERY = tonumber(os.getenv("VC2_EVERY") or "2")
local LIVE_AT = tonumber(os.getenv("VC2_LIVE_AT") or "1600")
local STOP_AT = tonumber(os.getenv("VC2_STOP_AT") or "5000")
local REALTIME = os.getenv("VC2_REALTIME") ~= "0"

local REPLAY, REPLAY_TO = {}, 0
if os.getenv("VC2_REPLAY") then
  REPLAY_TO = tonumber(os.getenv("VC2_REPLAY_TO"))
  for line in io.lines(os.getenv("VC2_REPLAY")) do
    local at, cmd = line:match("^(%d+) cmd (.+)$")
    if at and tonumber(at) < REPLAY_TO then REPLAY[tonumber(at)] = cmd end
  end
end

local m = manager.machine
local scr = m.screens[":screen"]
local log = assert(io.open(IPC .. "/log", "w"))

local function field(port, name)
  for _, f in pairs(m.ioport.ports[port].fields) do
    if f.name == name then return f end
  end
  error("no field " .. name .. " on " .. port)
end
local coin, start = field(":IN0", "Coin 1"), field(":IN0", "1 Player Start")
local trigger = field(":IN1", "P1 Trigger")
local gun_x, gun_y = field(":P1_X", "Lightgun X"), field(":P1_Y", "Lightgun Y")
for _, f in ipairs({gun_x, gun_y}) do
  log:write(string.format("# %s min=%s max=%s\n", f.name, tostring(f.minvalue), tostring(f.maxvalue)))
end
for port, p in pairs(m.ioport.ports) do
  for _, f in pairs(p.fields) do log:write("# port " .. port .. " " .. f.name .. "\n") end
end

-- The cabinet reacts to input edges, so shots are queued as down/up pairs.
local queue = {}
local function shoot(x, y, n)
  for _ = 1, n do
    queue[#queue + 1] = {x, y, 0}
    for _ = 1, 3 do queue[#queue + 1] = {x, y, 1} end
    for _ = 1, 3 do queue[#queue + 1] = {x, y, 0} end
  end
end

local last_seq = "0"
local function read_cmd(frame)
  local text = REPLAY[frame]
  if frame >= REPLAY_TO then
    local f = io.open(IPC .. "/cmd", "r")
    if not f then return end
    text = f:read("a")
    f:close()
  end
  if not text then return end
  local seq, x, y, shots, reload = text:match("^(%d+) (%-?%d+) (%-?%d+) (%d+) (%d+)")
  if not seq or seq == last_seq then return end
  last_seq = seq
  queue = {} -- a newer decision always replaces the old one
  if reload == "2" then -- continue after game over
    for i = 0, 19 do queue[#queue + 1] = {400, 210, 0, i < 10 and 1 or 0, 0} end
    for i = 0, 47 do queue[#queue + 1] = {400, 210, 0, 0, i % 16 < 8 and 1 or 0} end
  end
  if reload == "1" then shoot(gun_x.minvalue, gun_y.minvalue, 1) end
  if tonumber(shots) > 0 then shoot(tonumber(x), tonumber(y), tonumber(shots)) end
  log:write(string.format("%d cmd %s %s %s %s %s\n", frame, seq, x, y, shots, reload))
  log:flush()
end

m.video.throttled = false
while true do
  local frame = scr:frame_number()
  if frame < LIVE_AT then
    -- Attract mode -> coin -> START until the stage begins.
    gun_x:set_value(400); gun_y:set_value(210)
    coin:set_value((frame >= 40 and frame < 120 and frame % 20 < 10) and 1 or 0)
    start:set_value((frame >= 300 and frame < 1260 and frame % 16 < 8) and 1 or 0)
  else
    if frame == LIVE_AT then start:set_value(0) end
    if frame == math.max(LIVE_AT, REPLAY_TO) then m.video.throttled = REALTIME end
    read_cmd(frame)
    local q = table.remove(queue, 1)
    if q then
      gun_x:set_value(q[1]); gun_y:set_value(q[2]); trigger:set_value(q[3])
      coin:set_value(q[4] or 0); start:set_value(q[5] or 0)
    else
      trigger:set_value(0); coin:set_value(0); start:set_value(0)
    end
    if frame % EVERY == 0 and frame >= REPLAY_TO then
      local px, w, h = scr:pixels()
      local f = assert(io.open(IPC .. "/frame.tmp", "wb"))
      f:write(string.format("%d %d %d %.1f\n", frame, w, h, m.video.speed_percent * 100), px)
      f:close()
      os.rename(IPC .. "/frame.tmp", IPC .. "/frame")
    end
  end
  if frame >= STOP_AT then break end
  emu.wait_next_frame()
end
log:write("done\n"); log:close()
m:exit()
