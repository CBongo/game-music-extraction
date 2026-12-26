-- Load an SPC file into MAME's sound CPU, resume it, and log what it plays with capture_sequence.lua.
-- The cartridge must keep the main CPU stopped. For tools/snes_make_spc.py --check.
local machine = manager.machine
local file = assert(io.open(assert(os.getenv('GME_SPC_FILE')), 'rb'))
local spc = file:read('a')
file:close()
local function byte(offset) return spc:byte(offset + 1) end
local cpu = machine.devices[':soundcpu']
local space, main = cpu.spaces['program'], machine.devices[':maincpu'].spaces['program']
local aram = machine.memory.shares[':aram']
local frames = 0

emu.register_frame_done(function()
    frames = frames + 1
    if frames ~= 5 then return end
    for i = 0, 65535 do aram:write_u8(i, byte(0x100 + i)) end
    for i = 0, 127 do
        if i ~= 0x4C and i ~= 0x7C then
            space:write_u8(0xF2, i)
            space:write_u8(0xF3, byte(0x10100 + i))
        end
    end
    for i = 0, 3 do main:write_u8(0x2140 + i, byte(0x1F4 + i)) end
    for i = 0xFA, 0xFC do space:write_u8(i, byte(0x100 + i)) end
    space:write_u8(0xF1, byte(0x1F1))
    local state = cpu.state
    state.PC.value = byte(0x25) + 256 * byte(0x26)
    state.A.value, state.X.value, state.Y.value = byte(0x27), byte(0x28), byte(0x29)
    state.P.value, state.S.value = byte(0x2A), byte(0x2B)
    dofile(assert(os.getenv('GME_SPC_CAPTURE')))
    space:write_u8(0xF2, byte(0x1F2)) -- After the capture's taps are in place, so that it knows the register
end)
