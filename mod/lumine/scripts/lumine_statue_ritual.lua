local Elements = require("lumine_statue_elements")
local BASE = "lumine_seven_statue"
local FLASH = 1.08
local REVEAL = 1.32
local M = {}

function M.Show(inst, id)
    local element = Elements.Get(id)
    local bank = element and element.build or BASE
    if inst._statue_shown_bank ~= bank then
        inst._statue_shown_bank = bank
        inst.AnimState:SetBank(bank)
        inst.AnimState:SetBuild(bank)
        inst.AnimState:PlayAnimation("idle", true)
    end
end

function M.Rest(inst, id)
    M.Show(inst, id)
    inst.AnimState:SetLightOverride(0)
    inst.AnimState:SetMultColour(1, 1, 1, 1)
end

local function AtStatue(inst, prefab, dx, height, dz)
    local fx = SpawnPrefab(prefab)
    if fx then
        local x, y, z = inst.Transform:GetWorldPosition()
        fx.Transform:SetPosition(x + dx, y + height, z + dz)
    end
    return fx
end

local function Spark(inst, element, dx, height, dz)
    local fx = AtStatue(inst, "staffcastfx", dx, height, dz)
    if fx then
        local r, g, b = Elements.Tint(Elements.by_wire[element.wire])
        fx:SetUp({r, g, b})
    end
end

function M.Draw(inst, id, elapsed)
    local element = Elements[id]
    local r, g, b = Elements.Tint(id)
    local alpha, glow, blend
    if elapsed < REVEAL then
        M.Show(inst)
        local charge = math.min(1, elapsed / FLASH)
        glow, blend = .12 + charge * .68, charge * .55
        alpha = 1 - .95 * math.max(0, (elapsed - .79) / (REVEAL - .79))
    else
        M.Show(inst, id)
        local reveal = math.min(1, (elapsed - REVEAL) / (Elements.ritual_duration - REVEAL))
        alpha, glow, blend = .05 + reveal * .95, .7 * (1 - reveal), (1 - reveal) * .38
    end
    inst.AnimState:SetLightOverride(glow)
    inst.AnimState:SetMultColour(1 + (r - 1) * blend, 1 + (g - 1) * blend, 1 + (b - 1) * blend, alpha)

    if elapsed >= FLASH and not inst._statue_ritual_flash then
        inst._statue_ritual_flash = true
        if elapsed < REVEAL + .25 then
            AtStatue(inst, "collapse_small", 0, 0, 0)
            AtStatue(inst, "spawn_fx_small", 0, 1.15, 0)
            Spark(inst, element, 0, 1.75, 0)
            inst.SoundEmitter:PlaySound("dontstarve/common/ancienttable_repair")
        end
    end
end

function M.StartFX(inst, id)
    local element = Elements[id]
    inst.SoundEmitter:PlaySound("dontstarve/common/together/atrium_gate/key_in")
    Spark(inst, element, -.48, .62, .18)
    inst:DoTaskInTime(.33, function()
        if inst.pending_element == id then Spark(inst, element, .48, 1.28, 0) end
    end)
end

function M.CompleteFX(inst, id)
    Spark(inst, Elements[id], 0, 1.5, 0)
    inst.SoundEmitter:PlaySound("hookline_2/characters/hermit/house/stage2_place")
end

return M
