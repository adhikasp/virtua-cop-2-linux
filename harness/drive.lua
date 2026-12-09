-- drive.lua — scripted player for Virtua Cop 2 under MAME.
--
-- MAME loads this with -autoboot_script. It replays a plan (plans/<name>.json)
-- against the emulated cabinet and saves a frame every N frames. It is the
-- "hands" of the playtest: every input the game receives comes from here, so a
-- run is reproducible frame for frame.
--
-- It deliberately knows nothing about what the pictures mean. Reading the
-- result back is playtest.py's job, on the PNGs this writes.

local PLAN = os.getenv("VC2_PLAN") or error("VC2_PLAN not set")
local OUT = os.getenv("VC2_OUT") or error("VC2_OUT not set")

-- Tiny JSON reader: the plans are written by our own tooling, so they hold
-- nothing exotic (no floats in keys, no unicode escapes).
local function json(text)
  local pos = 1
  local function skip()
    while text:sub(pos, pos):match("[ \t\r\n]") do pos = pos + 1 end
  end
  local parse
  local function str()
    pos = pos + 1
    local buf = {}
    while true do
      local c = text:sub(pos, pos)
      if c == '"' then pos = pos + 1 break end
      if c == "\\" then pos = pos + 1; c = text:sub(pos, pos) end
      buf[#buf + 1] = c
      pos = pos + 1
    end
    return table.concat(buf)
  end
  local function num()
    local s = text:match("^-?%d+%.?%d*", pos)
    pos = pos + #s
    return tonumber(s)
  end
  local function arr()
    pos = pos + 1
    local out = {}
    skip()
    if text:sub(pos, pos) == "]" then pos = pos + 1 return out end
    while true do
      out[#out + 1] = parse()
      skip()
      local c = text:sub(pos, pos)
      pos = pos + 1
      if c == "]" then break end
    end
    return out
  end
  local function obj()
    pos = pos + 1
    local out = {}
    skip()
    if text:sub(pos, pos) == "}" then pos = pos + 1 return out end
    while true do
      skip()
      local k = str()
      skip()
      pos = pos + 1 -- ':'
      out[k] = parse()
      skip()
      local c = text:sub(pos, pos)
      pos = pos + 1
      if c == "}" then break end
    end
    return out
  end
  parse = function()
    skip()
    local c = text:sub(pos, pos)
    if c == "{" then return obj() end
    if c == "[" then return arr() end
    if c == '"' then return str() end
    if text:sub(pos, pos + 3) == "true" then pos = pos + 4 return true end
    if text:sub(pos, pos + 4) == "false" then pos = pos + 5 return false end
    return num()
  end
  return parse()
end

local fh = assert(io.open(PLAN, "r"))
local plan = json(fh:read("a"))
fh:close()

local m = manager.machine
local scr = m.screens[":screen"]

local function field(port, name)
  local p = m.ioport.ports[port]
  assert(p, "no port " .. port)
  for _, f in pairs(p.fields) do
    if f.name == name then return f end
  end
  error("no field " .. name .. " on " .. port)
end

-- The emulated cabinet's own inputs. Nothing else can move the game.
local IN = {
  coin1   = field(":IN0", "Coin 1"),
  start1  = field(":IN0", "1 Player Start"),
  trigger = field(":IN1", "P1 Trigger"),
  gun_x   = field(":P1_X", "Lightgun X"),
  gun_y   = field(":P1_Y", "Lightgun Y"),
}
for _, f in pairs(IN) do f:set_value(0) end

-- Resolve the plan into a fixed list of frame-stamped actions before the first
-- frame runs, so the schedule cannot shift under us mid-run.
local acts = {}
local function add(at, fn) acts[#acts + 1] = {at = at, fn = fn} end

for _, s in ipairs(plan.steps) do
  if s.kind == "tap" then
    -- Press and release. These inputs are edge-sampled by the cabinet, so a
    -- button that stays down is not a press: the release has to happen, and
    -- the whole tap has to fit inside the frame or two the game polls.
    local hold = s.frames or 8
    add(s.at, function() IN[s.input]:set_value(1) end)
    add(s.at + hold, function() IN[s.input]:set_value(0) end)
  elseif s.kind == "pulse" then
    -- A burst: `count` taps, one every `every` frames.
    for i = 0, (s.count or 1) - 1 do
      local at = s.at + i * (s.every or 24)
      add(at, function() IN[s.input]:set_value(1) end)
      add(at + (s.frames or 8), function() IN[s.input]:set_value(0) end)
    end
  elseif s.kind == "toggle" then
    -- Continuous alternation, `on` frames down and `off` frames up, repeated.
    -- This is what actually advances Virtua Cop 2's screens: the cabinet polls
    -- the start line and only reacts to a resumed edge, so one long hold (or a
    -- single tap) is swallowed. Alternating keeps offering fresh edges.
    local on = s.frames or 8
    local off = s.off or 8
    local span = on + off
    for i = 0, (s.count or 1) - 1 do
      local at = s.at + i * span
      add(at, function() IN[s.input]:set_value(1) end)
      add(at + on, function() IN[s.input]:set_value(0) end)
    end
  elseif s.kind == "aim" then
    add(s.at, function()
      IN.gun_x:set_value(s.x)
      IN.gun_y:set_value(s.y)
    end)
  elseif s.kind == "shot" then
    -- Named proof frame. Same counter caveat as below: we only control *when*.
    add(s.at, function() m.video:snapshot() end)
  end
end
table.sort(acts, function(a, b) return a.at < b.at end)

local every = plan.frame_every or 10
local stop_at = plan.stop_at or 2000
local cursor = 1
local dumped = 0

-- Diagnostics: proves the plan parsed before anything else can be blamed.
do
  local df = assert(io.open(OUT .. "/plan-parse.json", "w"))
  local names = {}
  for i, s in ipairs(plan.steps or {}) do names[i] = s.kind end
  df:write(string.format('{"name":%q,"steps":%d,"actions":%d,"kinds":[%s],"stop_at":%d}\n',
    plan.name or "", #(plan.steps or {}), #acts,
    '"' .. table.concat(names, '","') .. '"', stop_at))
  df:close()
end

while true do
  local frame = scr:frame_number()
  while cursor <= #acts and acts[cursor].at <= frame do
    acts[cursor].fn()
    cursor = cursor + 1
  end
  if frame % every == 0 then
    -- MAME numbers snapshots from its own counter and ignores the name we
    -- pass, so the frame is carried in the file's own index instead: the
    -- analyser reads frame index * frame_every back out of it.
    m.video:snapshot()
    dumped = dumped + 1
  end
  if frame >= stop_at then break end
  emu.wait_next_frame()
end

local f = assert(io.open(OUT .. "/run.json", "w"))
f:write(string.format("{\"plan\":%q,\"frames\":%d,\"dumps\":%d,\"actions\":%d}\n", plan.name or "", scr:frame_number(), dumped, #acts))
f:close()
m:exit()
