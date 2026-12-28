-- g3_notelog.lua
-- Plays songs with the game's own sound driver and logs the notes that it starts (gme-cq9.15).
-- tools/gradius3_driver_check.py and tools/gradius3_instrument_page.py run it. Settings come from the environment:
--   GME_G3_SONGS  "80:60 81:45.5": song command and seconds to play it
--   GME_G3_LOG    file for the log
--   GME_G3_DATA   optional, "0:e140e000... 8:...": the driver plays this data, in hexadecimal, as the voices of each song, to hear
--                 one patch or drum alone. The other voices are silent. Record it with MAME's -wavwrite.
--   GME_G3_VOICES optional, "058": the voices to hear in a recording. The others are muted at the sound chips, so that the driver plays
--                 as always. PCM voices are 8 and 9.
-- The log has a line "song 80" and lines "time kind voice position a b c clock", with times in updates of the driver. The clock is in
-- milliseconds since the machine started, which is also the start of a recording.
-- It updates its voices about every 4 ms, a little less often when it is busy. The kinds:
--   note   an FM or PCM note:  a = note number << 6 plus fine tuning (FM), or address step (PCM),  b = length in ticks,  c = patch (FM) or the
--          start of the sample in the PCM ROMs
--   drum   a sound of a kit:   a = kit << 4 | sound,  b = length in ticks,  c = 0
--   level  the volume of the note before: a = steps of 0.75 dB below the patch's loudness (FM), or volume from 0 to 127 (PCM)
--   rest, end                  a rest, the end of the voice
--   off    the key is released before the note is over
-- The position is the address of the note in the audio ROM.

dofile(debug.getinfo(1, "S").source:match("@?(.+[/\\])") .. "g3_common.lua")

local PC_IDLE_LO, PC_IDLE_HI = 0x0615, 0x0639  -- the driver waits for its timer
local SILENCE = 30                             -- frames between songs

local songs = {}
for song, seconds in os.getenv("GME_G3_SONGS"):gmatch("(%x+):([%d.]+)") do
    songs[#songs + 1] = {tonumber(song, 16), tonumber(seconds)}
end
local out = assert(io.open(os.getenv("GME_G3_LOG"), "w"))

local SONG_TABLE, SPARE = 0x3DB6, 0x5B11       -- voice pointers of the songs, start of their data
local main_mem, audio_mem, cpu
local taps = {}
local current, start, wait = 0, nil, 0

local function ram(offset) return audio_mem:read_u8(cpu.state["IX"].value + offset) end
local function ram16(offset) return ram(offset) | ram(offset + 1) << 8 end

local released, updates = {}, 0
local function log(kind, a, b, c)
    if not start then return end
    local voice = (cpu.state["IX"].value - VSTATE_BASE) // VSTATE_SIZE
    if voice >= VSTATE_COUNT then return end  -- sound effects
    if kind == "off" and released[voice] then return end
    if kind ~= "level" then released[voice] = kind == "off" end
    out:write(string.format("%d %s %d %04x %d %d %d %d\n", updates, kind, voice,
        ram16(5) - 1 & 0xFFFF, a, b, c, math.floor(manager.machine.time:as_double() * 1000)))
end

-- Address in the driver -> what to log when the CPU gets there
local hooks = {
    [0x0721] = function() updates = updates + 1 end,
    [0x1725] = function() log("note", cpu.state["HL"].value, ram16(0x0A), ram(VS_PATCH)) end,
    [0x1C62] = function() log("note", cpu.state["HL"].value, ram16(0x0A),
        (ram(0x30) & 3) << 17 | ram(0x31) << 16 | ram(0x32) << 8 | ram(0x33)) end,
    [0x17A1] = function() log("drum", ram(0x0F) << 4 | cpu.state["D"].value & 0x0F, ram16(0x0A), 0) end,
    [0x1DE1] = function() log("drum", ram(0x0F) << 4 | cpu.state["D"].value & 0x0F, ram16(0x0A), 0) end,
    [0x15E8] = function() if cpu.state["HL"].value == 0 then log("off", 0, 0, 0) end end,
    [0x0B75] = function() if ram(0x2F) ~= 0 then log("off", 0, 0, 0) end end,
    [0x1798] = function() log("level", cpu.state["A"].value, 0, 0) end,
    [0x17EA] = function() log("level", cpu.state["A"].value, 0, 0) end,
    [0x1CF3] = function() log("level", cpu.state["BC"].value >> 4, 0, 0) end,
    [0x1E43] = function() log("level", cpu.state["BC"].value >> 4, 0, 0) end,
    [0x17F7] = function() log("rest", 0, 0, 0) end,
    [0x0856] = function() log("end", 0, 0, 0) end,
    [0x0A7F] = function() log("end", 0, 0, 0) end,
}

local function send(command)
    main_mem:write_u8(SOUND_LATCH_ADDR, command)
    main_mem:write_u8(SOUND_IRQ_ADDR, 0xFF)
end

-- Put our own data in the ROM. Only after the start, because the driver first checks its ROM
local function replace_songs()
    local data = os.getenv("GME_G3_DATA")
    if data then
        local rom, at, pointers = manager.machine.memory.regions[":audiocpu"], SPARE + 1, {}
        rom:write_u8(SPARE, 0xFF)
        for voice, bytes in data:gmatch("(%d):(%x+)") do
            pointers[tonumber(voice)] = at
            for byte in (bytes .. "ff"):gmatch("%x%x") do
                rom:write_u8(at, tonumber(byte, 16))
                at = at + 1
            end
        end
        for _, song in ipairs(songs) do
            for voice = 0, VSTATE_COUNT - 1 do
                local entry, pointer = SONG_TABLE + 20 * (song[1] - 0x80) + 2 * voice, pointers[voice] or SPARE
                rom:write_u8(entry, pointer & 0xFF)
                rom:write_u8(entry + 1, pointer >> 8)
            end
        end
    end
end

local function mute_voices()
    local voices, register = os.getenv("GME_G3_VOICES"), 0
    if not voices then return end
    local function heard(voice) return voices:find(tostring(voice), 1, true) end
    taps[#taps + 1] = audio_mem:install_write_tap(YM_ADDR_PORT, YM_DATA_PORT, "g3_mute_fm", function(offset, data)
        if offset == YM_ADDR_PORT then
            register = data
        elseif register == 8 and not heard(data & 7) then
            return data & 7  -- key on: without operators, it is a key off
        end
        return data
    end)
    local volume = K7232_BASE + K7232_VOL_REG
    taps[#taps + 1] = audio_mem:install_write_tap(volume, volume, "g3_mute_pcm", function(offset, data)
        return data & ((heard(8) and 0xF0 or 0) | (heard(9) and 0x0F or 0))
    end)
end

local function init()
    main_mem = manager.machine.devices[":maincpu"].spaces["program"]
    cpu = manager.machine.devices[":audiocpu"]
    audio_mem = cpu.spaces["program"]
    halt_main_cpu(main_mem)
    mute_voices()
    for address, hook in pairs(hooks) do
        taps[#taps + 1] = audio_mem:install_read_tap(address, address, "g3_note" .. address, function(offset, data)
            if cpu.state["PC"].value - address & 0xFFFF <= 1 then hook() end
            return data
        end)
    end
end

G3_frames = emu.add_machine_frame_notifier(function()
    local now = manager.machine.time:as_double()
    if not cpu then
        init()
    elseif start then
        if now - start >= songs[current][2] then
            start = nil
            send(0)
            wait = SILENCE
        end
    elseif wait > 0 then
        wait = wait - 1
    elseif now > 3 and cpu.state["PC"].value >= PC_IDLE_LO and cpu.state["PC"].value <= PC_IDLE_HI then
        if current == 0 then replace_songs() end
        current = current + 1
        if not songs[current] then
            out:close()
            manager.machine:exit()
            return
        end
        out:write(string.format("song %02x\n", songs[current][1]))
        start = now
        send(songs[current][1])
    end
end)
