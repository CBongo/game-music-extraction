-- Log how the FF6 driver plays a song: S-DSP register writes and note starts, with their times.
-- Used by instrument_analysis/snes_sequence.py, which describes the trace format.
local machine = manager.machine
local function env(name) return (assert(os.getenv(name), 'missing ' .. name)) end
local out = assert(io.open(env('GME_SEQ_TRACE'), 'wb'))
local seconds, dry = tonumber(env('GME_SEQ_SECONDS')), env('GME_SEQ_DRY') == '1'
local muted = tonumber(env('GME_SEQ_MUTED_VOICES'))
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
        dump('song', 0x1C00, 0x1C00 + tonumber(env('GME_SEQ_SONG_BYTES')) - 1)
    end
    writes = writes + 1
    out:write(string.format('D %.7f %02x %02x %02x\n', now(), latch, value, applied))
    return applied
end))

-- $F761+X gets the key of a new note, or the target of a slide; $02+X is past the note command
taps[2] = ram:install_write_tap(0xF760, 0xF77F, 'note', guard(function(address, value)
    if address % 2 == 0 then return end
    local x = address - 0xF761
    notes = notes + 1
    out:write(string.format('N %.7f %x %02x %04x %04x\n', now(), x, value,
        ram:read_u8(2 + x) + 256 * ram:read_u8(3 + x), pc.value))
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
