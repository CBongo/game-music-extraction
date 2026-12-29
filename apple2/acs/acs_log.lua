-- acs_log.lua
-- Plays the songs of Adventure Construction Set with the game's own sound driver and logs the sound (gme-cq9.23).
-- tools/acs_apple_driver_check.py runs it. Settings come from the environment:
--   GME_ACS_GRAB    memory grab of the running game, $0400-$BFFF
--   GME_ACS_LOG     file for the log
--   GME_ACS_SONGS   "number:seconds" of each song to play, with commas
-- The log has a line "song number", and then for the Mockingboard a line per event: "time period1 period2 period3 mixer volume1 volume2
-- volume3". For the speaker it has a line for each row of clicks at one distance: "time distance clicks". "end time" is where the driver
-- stopped by itself.

local BOOT, PAUSE = 2, 0.2  -- seconds
local grab = assert(io.open(os.getenv("GME_ACS_GRAB"), "rb")):read("a")
local out = assert(io.open(os.getenv("GME_ACS_LOG"), "w"))
local songs = {}
for number, seconds in os.getenv("GME_ACS_SONGS"):gmatch("(%d+):([%d.]+)") do songs[#songs + 1] = {tonumber(number), tonumber(seconds)} end

local cpu = manager.machine.devices[":maincpu"]
local memory = cpu.spaces["program"]
local registers, latch, data = {}, 0, 0
local current, stop, finished = 0, BOOT, false
local first, last, distance, clicks  -- of the speaker

local function now() return manager.machine.time:as_double() end

local function flush()
    if clicks and clicks > 0 then out:write(string.format("%.6f %.7f %d\n", first, distance, clicks)) end
    clicks = nil
end

local function start(song)
    for i = 1, #grab do memory:write_u8(0x3FF + i, grab:byte(i)) end
    memory:write_u8(0x7909, 1)  -- play until the counter at $790A runs out
    memory:write_u16(0x790A, 0xFFFF)
    memory:write_u32(0x03AD, 0xC46000A9)  -- LDA #0, RTS for a routine that asks for a key. $03B0: slot 4
    memory:write_u8(0x03B2, 0)
    -- SEI, CLD, LDX #$FF, TXS, JSR $7903, LDA #song, JSR $7900, JSR $7906, STA $0320, JMP *
    local stub = {0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0x20, 0x03, 0x79, 0xA9, song, 0x20, 0x00, 0x79, 0x20, 0x06, 0x79, 0x8D, 0x20, 0x03, 0x4C, 0x13, 0x03}
    for i, value in ipairs(stub) do memory:write_u8(0x2FF + i, value) end
    cpu.state["PC"].value = 0x300
end

-- Kept in globals, or they would be collected
board = memory:install_write_tap(0xC400, 0xC401, "board", function(address, value)
    if address == 0xC401 then
        data = value
    elseif value == 7 then
        latch = data
    elseif value == 6 then
        registers[latch] = data
        if latch == 13 and current > 0 then
            local r = registers
            out:write(string.format("%.6f %d %d %d %d %d %d %d\n", now(), r[0] | (r[1] & 15) << 8, r[2] | (r[3] & 15) << 8,
                r[4] | (r[5] & 15) << 8, r[7], r[8], r[9], r[10]))
        end
    end
end)
speaker = memory:install_read_tap(0xC030, 0xC030, "speaker", function()
    if current == 0 then return end
    local time = now()
    if clicks and clicks > 0 and math.abs(time - last - distance) > 3e-6 or clicks and time - last > 0.03 then flush() end
    if not clicks then
        first, distance, clicks = time, 0, 0
    else
        if clicks == 0 then distance = time - last end
        clicks = clicks + 1
    end
    last = time
end)
ending = memory:install_write_tap(0x0320, 0x0320, "ending", function()
    if current > 0 and not finished then
        flush()
        out:write(string.format("end %.6f\n", now()))
        finished, stop = true, now() + PAUSE
    end
end)
notifier = emu.add_machine_frame_notifier(function()
    if now() < stop then return end
    flush()
    current = current + 1
    if current > #songs then
        out:close()
        manager.machine:exit()
        return
    end
    out:write(string.format("song %d\n", songs[current][1]))
    finished, stop = false, now() + songs[current][2]
    start(songs[current][1])
end)
