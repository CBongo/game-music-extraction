-- Write the state of the sound CPU at a song's first key-on, for tools/snes_make_spc.py.
-- Lines: "R pc a x y psw sp", "D" with the 128 S-DSP registers, "I" with $F0-$FF and "A" with all 64 KB of sound RAM.
local machine = manager.machine
local out = assert(io.open(assert(os.getenv('GME_SEQ_TRACE')), 'wb'))
local cpu = assert(machine.devices[':soundcpu'])
local space = assert(cpu.spaces['program'])
local aram = assert(machine.memory.shares[':aram'])
local frames, done, failure = 0, false, nil

local function hex(count, read)
    local bytes = {}
    for i = 0, count - 1 do bytes[#bytes + 1] = string.format('%02x', read(i)) end
    return table.concat(bytes)
end

local function dump()
    local state, latch = cpu.state, aram:read_u8(0xF2)
    out:write(string.format('R %x %x %x %x %x %x\n', state.CURPC.value, state.A.value, state.X.value, state.Y.value,
        state.P.value, state.S.value))
    -- The RAM below the registers keeps what the driver wrote, also to the timers, which can't be read back.
    -- $F4-$F7 are the exception: a read gives what the game last sent
    out:write('I ', hex(16, function(i)
        return (i >= 4 and i <= 7 and space or aram):read_u8(0xF0 + i)
    end), '\n')
    out:write('A ', hex(65536, function(i) return aram:read_u8(i) end), '\n')
    out:write('D ', hex(128, function(i) space:write_u8(0xF2, i); return space:read_u8(0xF3) end), '\n')
    space:write_u8(0xF2, latch)
end

local tap = space:install_write_tap(0xF3, 0xF3, 'dsp', function(_, value)
    if done or value == 0 or aram:read_u8(0xF2) ~= 0x4C then return end
    done = true
    local ok, message = pcall(dump)
    if not ok then failure = tostring(message) end
end)

emu.register_frame_done(function()
    frames = frames + 1
    if not done then tap:reinstall() end -- MAME drops it when the memory map changes, as when the IPL ROM is switched off
    if done or frames > 1800 then
        out:write('E ', done and not failure and 'ok' or 'failed: ' .. (failure or 'no key-on'):gsub('%s+', ' '), '\n')
        out:close()
        machine:exit()
    end
end)
