-- pac_log.lua
-- Plays Pac-Man's songs with the game's own sound driver and logs the sound registers (gme-cq9.19).
-- tools/pacman_driver_check.py runs it. Settings come from the environment:
--   GME_PAC_LOG    file for the log
--   GME_PAC_FRAMES frames to play each song
-- The log has a line "song 0 clock", with the time in seconds, and a line per frame: "frequency volume wave" for voices 1 and 2. The frequencies
-- are those of the sound chip's 20 bit counter, so voice 2's 16 bits are shifted. Voice 3 has no music.

local BOOT, SILENCE = 600, 30  -- frames: self test, pause between songs
local SONGS = 2
local out = assert(io.open(os.getenv("GME_PAC_LOG"), "w"))
local length = tonumber(os.getenv("GME_PAC_FRAMES"))
local frame, song = 0, -1

local function number(memory, address, digits)
    local value = 0
    for i = digits - 1, 0, -1 do value = value << 4 | memory:read_u8(address + i) & 15 end
    return value
end

-- Kept in a global, or it would be collected
notifier = emu.add_machine_frame_notifier(function()
    local memory = manager.machine.devices[":maincpu"].spaces["program"]
    frame = frame + 1
    local time = frame - BOOT
    if time < 0 then return end
    local position = time % (length + SILENCE)
    -- What the interrupt routine copies to the sound chip in the next frame
    if position > 0 and position <= length then
        out:write(string.format("%d %d %d %d %d %d\n",
            number(memory, 0x4E8C, 5), memory:read_u8(0x4E91) & 15, memory:read_u8(0x4ECF) & 7,
            number(memory, 0x4E92, 4) << 4, memory:read_u8(0x4E96) & 15, memory:read_u8(0x4EDF) & 7))
    end
    if position == 0 then
        song = song + 1
        if song == SONGS then
            out:close()
            manager.machine:exit()
            return
        end
        out:write(string.format("song %d %.4f\n", song, manager.machine.time:as_double()))
        memory:write_u8(0x4ECC, 1 << song)  -- voice 1 and 2 play the song of the highest bit
        memory:write_u8(0x4EDC, 1 << song)
    elseif position == length then
        memory:write_u8(0x4ECC, 0)
        memory:write_u8(0x4EDC, 0)
    end
end)
