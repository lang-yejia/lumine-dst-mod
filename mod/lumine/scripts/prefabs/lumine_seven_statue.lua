local Elements = require("lumine_statue_elements")
local Ritual = require("lumine_statue_ritual")
local assets = {
    Asset("ANIM", "anim/lumine_seven_statue.zip"),
    Asset("ATLAS", "images/inventoryimages/lumine_seven_statue-icon.xml"),
    Asset("IMAGE", "images/inventoryimages/lumine_seven_statue-icon.tex"),
}
for _, id in ipairs(Elements.order) do
    assets[#assets + 1] = Asset("ANIM", "anim/" .. Elements[id].build .. ".zip")
end
local prefabs = {"staffcastfx", "collapse_small", "spawn_fx_small"}

local function LoopName(inst)
    return not inst.fixed_element and inst.near and "proximity_loop" or "idle"
end

local function SetLoop(inst)
    local name = LoopName(inst)
    if not inst.AnimState:IsCurrentAnimation(name) then
        inst.AnimState:PlayAnimation(name, true)
    end
end

local function OnNear(inst)
    inst.near = true
    if not inst.fixed_element and not inst.pending_element then SetLoop(inst) end
end

local function OnFar(inst)
    inst.near = false
    if not inst.fixed_element and not inst.pending_element then SetLoop(inst) end
end

local function Resonate(inst, element)
    if inst.fixed_element ~= element then return end
    Ritual.CompleteFX(inst, element)
end

local function HasOffered(inst, element)
    return inst.fixed_element ~= nil and inst.fixed_element == element
end

local function OnElementDirty(inst)
    local id = Elements.by_wire[inst._statue_element:value()]
    if id then Ritual.Rest(inst, id) end
end

local function Register(inst, add)
    local index = TheWorld and TheWorld.components.luminestatueindex
    if index then index:Change(inst, add) end
end

local function Complete(inst)
    local id, actor = inst.pending_element, inst._statue_ritual_actor
    inst._statue_ritual_task:Cancel()
    inst._statue_ritual_task, inst._statue_ritual_started, inst._statue_ritual_actor = nil, nil, nil
    inst.fixed_element, inst.pending_element = id, nil
    inst._statue_element:set(Elements[id].wire)
    inst._statue_ritual_target:set(0)
    inst.components.workable:SetWorkable(true)
    Ritual.Rest(inst, id)
    Register(inst, true)
    Ritual.CompleteFX(inst, id)
    if actor and actor:IsValid() and actor.userid == inst.statue_owner then
        local journey = actor.components.luminejourney
        local changed = journey and actor:GetDistanceSqToInst(inst) <= 4.5^2 and journey:Resonate(id)
        if actor.components.talker then
            actor.components.talker:Say(Elements[id].name .. "元素神像已觉醒。" .. (changed and "已切换共鸣。" or ""))
        end
        actor:PushEvent("lumine_statue_converted")
    end
end

local function TickRitual(inst)
    local elapsed = GetTime() - inst._statue_ritual_started
    if elapsed >= Elements.ritual_duration then Complete(inst)
    else Ritual.Draw(inst, inst.pending_element, elapsed) end
end

local function BeginRitual(inst, id, remaining, actor)
    inst.pending_element = id
    inst._statue_ritual_started = GetTime() - (Elements.ritual_duration - remaining)
    inst._statue_ritual_actor = actor
    inst._statue_ritual_target:set(Elements[id].wire)
    inst.components.workable:SetWorkable(false)
    if actor then Ritual.StartFX(inst, id) end
    Ritual.Draw(inst, id, Elements.ritual_duration - remaining)
    inst._statue_ritual_task = inst:DoPeriodicTask(.05, TickRitual)
end

local function Convert(inst, id, owner)
    local element = Elements.Get(id)
    if not element then return false, "请选择一种元素。" end
    if inst.fixed_element then return false, "这座神像的元素已经永久固定。" end
    if inst.pending_element or inst._statue_submitting then return false, "这座神像正在灌注。" end
    if not owner or not owner:IsValid() or not owner.userid or owner.userid == ""
        or owner:HasTag("playerghost") or owner:GetDistanceSqToInst(inst) > 4.5^2 then
        return false, "请靠近神像再提交材料。"
    end
    if inst.statue_owner and inst.statue_owner ~= owner.userid then
        return false, "只有建造者可以转化这座神像。"
    end
    local inventory = owner.components.inventory
    if not inventory then return false, "无法读取随身材料。" end
    local missing = {}
    for _, entry in ipairs(element.offering) do
        local enough, count = inventory:Has(entry[1], entry[2], false)
        if not enough then missing[#missing + 1] = Elements.MaterialName(entry[1]) .. " ×" .. (entry[2] - (count or 0)) end
    end
    if #missing > 0 then return false, "仍需 " .. table.concat(missing, "、") end

    -- Has(..., false) and ConsumeByName both use pockets, active item and equipped backpack.
    inst._statue_submitting = true
    for _, entry in ipairs(element.offering) do inventory:ConsumeByName(entry[1], entry[2]) end
    inst.statue_owner = owner.userid
    BeginRitual(inst, id, Elements.ritual_duration, owner)
    inst._statue_submitting = nil
    return true
end

local function OnHammered(inst)
    inst.components.lootdropper:DropLoot()
    inst:Remove()
end

local function OnSave(inst, data)
    -- EntityScript passes the save table in and reads the return value as GUID references.
    data.fixed_version = 2
    data.element = inst.fixed_element
    data.owner = inst.statue_owner
    if inst.pending_element then
        data.pending = inst.pending_element
        data.remaining = math.max(.01, Elements.ritual_duration - (GetTime() - inst._statue_ritual_started))
    end
end

local function OnLoad(inst, data)
    inst.fixed_element = Elements.LegacyElement(data)
    inst.statue_owner = data and data.fixed_version and type(data.owner) == "string" and data.owner ~= ""
        and data.owner or nil
    inst._statue_element:set(inst.fixed_element and Elements[inst.fixed_element].wire or 0)
    Ritual.Rest(inst, inst.fixed_element)
    if inst.fixed_element then
        Register(inst, true)
    elseif data and inst.statue_owner and Elements.Get(data.pending) then
        local remaining = tonumber(data.remaining)
        if not remaining or remaining ~= remaining then remaining = Elements.ritual_duration end
        BeginRitual(inst, data.pending, math.clamp(remaining, .01, Elements.ritual_duration))
    end
end

local function fn()
    local inst = CreateEntity()
    inst.entity:AddTransform()
    inst.entity:AddAnimState()
    inst.entity:AddSoundEmitter()
    inst.entity:AddNetwork()
    inst:SetDeploySmartRadius(1.5)
    MakeObstaclePhysics(inst, 0.55)
    inst.AnimState:SetBank("lumine_seven_statue")
    inst.AnimState:SetBuild("lumine_seven_statue")
    inst.AnimState:PlayAnimation("idle", true)
    inst._statue_shown_bank = "lumine_seven_statue"
    inst:AddTag("structure")
    inst:AddTag("lumine_seven_statue")
    inst._statue_element = net_tinybyte(inst.GUID, "lumine.statue.element", "lumine_statue_element_dirty")
    inst._statue_ritual_target = net_tinybyte(inst.GUID, "lumine.statue.ritual_target")
    inst.entity:SetPristine()
    if not TheWorld.ismastersim then
        inst:ListenForEvent("lumine_statue_element_dirty", OnElementDirty)
        return inst
    end
    inst.near = false
    inst:ListenForEvent("onbuilt", function(_, data)
        local builder = data and data.builder
        if not inst.fixed_element and not inst.pending_element and builder and builder.userid and builder.userid ~= "" then
            inst.statue_owner = builder.userid
        end
    end)
    inst:ListenForEvent("onremove", function() Register(inst, false) end)
    inst.Resonate = Resonate
    inst.HasOffered = HasOffered
    inst.Convert = Convert
    inst.OnSave = OnSave
    inst.OnLoad = OnLoad
    inst:AddComponent("inspectable")
    inst:AddComponent("playerprox")
    inst.components.playerprox:SetDist(3, 4)
    inst.components.playerprox:SetOnPlayerNear(OnNear)
    inst.components.playerprox:SetOnPlayerFar(OnFar)
    inst:AddComponent("lootdropper")
    inst:AddComponent("workable")
    inst.components.workable:SetWorkAction(ACTIONS.HAMMER)
    inst.components.workable:SetWorkLeft(6)
    inst.components.workable:SetOnFinishCallback(OnHammered)
    return inst
end

return Prefab("lumine_seven_statue", fn, assets, prefabs),
    MakePlacer("lumine_seven_statue_placer", "lumine_seven_statue", "lumine_seven_statue", "idle")
