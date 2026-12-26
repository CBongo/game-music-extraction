-- Log how a Square SNES driver plays a song: S-DSP register writes and note starts, with their times.
-- Used by instrument_analysis/snes_sequence.py, which describes the trace format.
local machine = manager.machine
local function env(name) return (assert(os.getenv(name), 'missing ' .. name)) end
local out = assert(io.open(env('GME_SEQ_TRACE'), 'wb'))
local seconds, dry = tonumber(env('GME_SEQ_SECONDS')), env('GME_SEQ_DRY') == '1'
local muted = tonumber(env('GME_SEQ_MUTED_VOICES'))
-- Where the driver stores the key of a new note: first address, bytes, and the instructions that matter (0 = any)
local note = {}
for _, name in ipairs({'first', 'size', 'pc', 'voice', 'pointer', 'octave', 'song'}) do
    note[name] = tonumber(env('GME_SEQ_NOTE_' .. name:upper()))
end
local cpu = assert(machine.devices[':soundcpu'])
local ram = assert(cpu.spaces['program'])
local pc = cpu.state['CURPC']
local latch, writes, notes, frames, first, failure = 0, 0, 0, 0, nil, nil
local taps = {}
local function now() return machine.time:as_double() end

local function guard(callback)
    return function(...)
        local ok, result = pcall(callback, ...)
        if ok then return result end
        failure = failure or tostring(result)
    end
end

-- The driver has loaded the song when it keys on the first voice. The caller checks this memory.
local function dump(name, from, to)
    local bytes = {}
    for address = from, to do bytes[#bytes + 1] = string.format('%02x', ram:read_u8(address)) end
    out:write('M ', name, ' ', table.concat(bytes), '\n')
end

taps[1] = ram:install_write_tap(0xF2, 0xF3, 'dsp', guard(function(address, value)
    if address == 0xF2 then latch = value; return end
    local applied = value
    if latch & 0x8E == 0 and muted & (1 << (latch >> 4)) ~= 0 then applied = 0 end -- voice volumes
    if dry and (latch == 0x2C or latch == 0x3C) then applied = 0 end -- echo volumes
    if latch == 0x4C and value ~= 0 and not first then
        first = now()
        dump('driver', 0x0200, 0x0200 + tonumber(env('GME_SEQ_DRIVER_BYTES')) - 1)
        dump('song', note.song, note.song + tonumber(env('GME_SEQ_SONG_BYTES')) - 1)
    end
    writes = writes + 1
    out:write(string.format('D %.7f %02x %02x %02x\n', now(), latch, value, applied))
    return applied
end))

-- X is twice the voice: from the address (one key per voice, two bytes apart), or from the variable note.voice.
-- note.pointer+X is past the note command; with note.octave, the pointer is shared, the value is a note without
-- its octave (12 and up are rests and ties), and note.voice counts voices.
taps[2] = ram:install_write_tap(note.first, note.first + note.size - 1, 'note', guard(function(address, value)
    if (address - note.first) % 2 ~= 0 or (note.pc ~= 0 and pc.value ~= note.pc) then return end
    local x, pointer = address - note.first, note.pointer
    if note.voice ~= 0 then x = ram:read_u8(note.voice) end
    if note.octave ~= 0 then
        if value >= 12 then return end
        value = value + 12 * ram:read_u8(note.octave + x)
        x = 2 * x
    else
        pointer = pointer + x
    end
    notes = notes + 1
    out:write(string.format('N %.7f %x %02x %04x %04x\n', now(), x, value & 0xFF,
        ram:read_u8(pointer) + 256 * ram:read_u8(pointer + 1), pc.value))
end))

emu.register_frame_done(function()
    frames = frames + 1
    -- MAME drops taps when the memory map changes, as when the IPL ROM is switched off
    for _, tap in ipairs(taps) do tap:reinstall() end
    if failure or (first and now() >= first + seconds) or frames > 1800 + 61 * seconds then
        out:write(string.format('E %.7f %d %d %s\n', now(), writes, notes,
            failure and 'failed: ' .. failure:gsub('%s+', ' ') or first and 'ok' or 'failed: no key-on'))
        out:close()
        machine:exit()
    end
end)
