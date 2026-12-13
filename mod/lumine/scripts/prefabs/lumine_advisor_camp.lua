local Camp = require("paimon/advisor_camp")
local assets = {Asset("ANIM", "anim/sign_home.zip"), Asset("ANIM", "anim/firefighter_placement.zip")}
local RING = "firefighter_placement"
local SCALE = 1.55 * Camp.RADIUS / TUNING.FIRE_DETECTOR_RANGE

local function OnBuilt(inst, data)
    local builder = data and data.builder
    local advisor = builder and builder.components.lumineadvisor
    local world = TheWorld.components.lumineadvisorworld
    if advisor and builder.userid and world then
        world:SetCamp(inst, builder.userid)
        advisor.camp_shard = Camp.Shard()
        advisor.camp_history = nil
        advisor:InvalidateCamp()
    end
end

local function OnLoad(inst, data)
    local world = TheWorld.components.lumineadvisorworld
    if world and data and type(data.owner) == "string" and data.owner ~= "" then
        world:SetCamp(inst, data.owner)
    end
end

local function Sign(anim)
    anim:SetBank("sign_home")
    anim:SetBuild("sign_home")
    anim:PlayAnimation("idle")
    anim:SetMultColour(.70, .88, .95, 1)
end

local function PlacerPostInit(inst)
    local sign = CreateEntity()
    sign.entity:SetCanSleep(false)
    sign.persists = false
    sign.entity:AddTransform()
    sign.entity:AddAnimState()
    sign:AddTag("CLASSIFIED")
    sign:AddTag("NOCLICK")
    sign:AddTag("placer")
    sign.Transform:SetScale(1 / SCALE, 1 / SCALE, 1 / SCALE)
    Sign(sign.AnimState)
    sign.AnimState:SetLightOverride(1)
    sign.entity:SetParent(inst.entity)
    inst.components.placer:LinkEntity(sign)
end

local function fn()
    local inst = CreateEntity()
    inst.entity:AddTransform()
    inst.entity:AddAnimState()
    inst.entity:AddNetwork()
    inst:AddTag("structure")
    MakeObstaclePhysics(inst, .2)
    Sign(inst.AnimState)
    inst.entity:SetPristine()
    if not TheWorld.ismastersim then return inst end

    inst:AddComponent("inspectable")
    inst:AddComponent("workable")
    inst.components.workable:SetWorkAction(ACTIONS.HAMMER)
    inst.components.workable:SetWorkLeft(3)
    inst:AddComponent("lootdropper")
    inst.components.lootdropper:SetLoot({"boards", "cutstone"})
    inst.components.workable:SetOnFinishCallback(function(ent)
        ent.components.lootdropper:DropLoot()
        ent:Remove()
    end)
    inst:ListenForEvent("onbuilt", OnBuilt)
    inst:ListenForEvent("onremove", function(ent)
        local world = TheWorld.components.lumineadvisorworld
        if world then world:RemoveCamp(ent) end
    end)
    inst.OnSave = function(ent, data) data.owner = ent.camp_owner end
    inst.OnLoad = OnLoad
    return inst
end

return Prefab(Camp.PREFAB, fn, assets),
    MakePlacer(Camp.PREFAB .. "_placer", RING, RING, "idle", true, nil, nil, SCALE, nil, nil, PlacerPostInit)
