local Rules = require("cryo/rules")

local assets = {
    Asset("ANIM", "anim/deerclops_icespike.zip"),
    Asset("ANIM", "anim/deerclops_mutated_actions.zip"),
    Asset("ANIM", "anim/deerclops_mutated.zip"),
    Asset("ANIM", "anim/deer_ice_circle.zip"),
    Asset("ANIM", "anim/forcefield.zip"),
    Asset("ANIM", "anim/lumine_cryo_lance.zip"),
}

local function Visual(bank, build, animation, looping, scale, ground, sound)
    local inst = CreateEntity()
    inst.entity:AddTransform()
    inst.entity:AddAnimState()
    if sound then inst.entity:AddSoundEmitter() end
    inst.entity:AddNetwork()
    inst:AddTag("FX")
    inst:AddTag("NOCLICK")
    inst.persists = false
    inst.Transform:SetScale(scale, scale, scale)
    inst.AnimState:SetBank(bank)
    inst.AnimState:SetBuild(build)
    inst.AnimState:PlayAnimation(animation, looping)
    inst.AnimState:SetMultColour(.68, .88, 1, .9)
    inst.AnimState:SetLightOverride(.35)
    if ground then
        inst.AnimState:SetOrientation(ANIM_ORIENTATION.OnGround)
        inst.AnimState:SetLayer(LAYER_BACKGROUND)
        inst.AnimState:SetSortOrder(3)
    end
    inst.entity:SetPristine()
    return inst
end

local function Meteor()
    -- Native mutated deerclops's thrown eye_crystal frame, isolated from its body animation.
    local inst = Visual("lumine_cryo_lance", "deerclops_mutated", "idle", true, 1.28)
    inst.Transform:SetEightFaced()
    inst.AnimState:SetMultColour(.82, .94, 1, 1)
    inst.entity:SetCanSleep(false)
    return inst
end

local function Shield()
    local inst = Visual("forcefield", "forcefield", "open", false, 1)
    inst.AnimState:PushAnimation("idle_loop", true)
    -- Apply on every peer, rather than changing only the server's vanilla FX instance.
    inst.AnimState:SetMultColour(.18, .62, 1, .62)
    inst.AnimState:SetAddColour(.02, .10, .18, 0)
    if TheWorld.ismastersim then
        for index = 1, 3 do
            local crystal = SpawnPrefab("lumine_cryo_shield_crystal")
            if crystal then
                inst:AddChild(crystal)
                local angle = index * TWOPI / 3
                crystal.Transform:SetPosition(.48 * math.cos(angle), .8, .48 * math.sin(angle))
            end
        end
    end
    return inst
end

local function RemoveAfterAnimation(inst, fallback)
    if TheWorld.ismastersim then
        inst:ListenForEvent("animover", inst.Remove)
        inst:DoTaskInTime(fallback, inst.Remove)
    end
    return inst
end

local function Impact()
    return RemoveAfterAnimation(Visual("deerclops", "deerclops_mutated", "ice_impact", false, 1.3), 1.2)
end

local function MeteorImpact()
    local inst = Visual("deerclops", "deerclops_mutated", "ice_impact", false, 1.95, false, true)
    inst.AnimState:SetLightOverride(.65)
    if TheWorld.ismastersim then
        -- Let the caller place the FX before the positional sound starts.
        inst:DoTaskInTime(0, function(fx)
            fx.SoundEmitter:PlaySound("dontstarve/common/break_iceblock")
        end)
    end
    return RemoveAfterAnimation(inst, 1.2)
end

local function Field()
    -- The native ice circle uses scale 2.2 for a radius of 5.5 world units.
    local scale = 2.2 * Rules.field.radius / 5.5
    return Visual("deer_ice_circle", "deer_ice_circle", "loop", true, scale, true)
end

local function Weapon()
    local inst = Visual("deerclops_icespike", "deerclops_icespike", "spike1", true, .22)
    inst.entity:AddFollower()
    return inst
end

local function Crystal()
    local inst = Visual("deerclops_icespike", "deerclops_icespike", "spike_big1", false, .24)
    inst.AnimState:SetFrame(9)
    inst.AnimState:Pause()
    return inst
end

return Prefab("lumine_cryo_meteor", Meteor, assets),
    Prefab("lumine_cryo_impact", Impact, assets),
    Prefab("lumine_cryo_meteor_impact", MeteorImpact, assets),
    Prefab("lumine_cryo_field", Field, assets),
    Prefab("lumine_cryo_weapon_fx", Weapon, assets),
    Prefab("lumine_cryo_shield_crystal", Crystal, assets),
    Prefab("lumine_cryo_shield_fx", Shield, assets, {"lumine_cryo_shield_crystal"})
