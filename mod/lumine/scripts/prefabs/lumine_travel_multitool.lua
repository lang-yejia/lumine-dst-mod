local Durability = require("lumine_gear_durability")

local NAME = "lumine_travel_multitool"
local ATLAS = "images/inventoryimages/" .. NAME .. ".xml"
local WORK = {
    { action = ACTIONS.CHOP, cost = 1 },
    { action = ACTIONS.MINE, cost = 3 },
    { action = ACTIONS.DIG, cost = 4 },
}

local assets = {
    Asset("ANIM", "anim/" .. NAME .. ".zip"),
    Asset("ATLAS", ATLAS),
    Asset("IMAGE", "images/inventoryimages/" .. NAME .. ".tex"),
}

local function OnEquip(_, owner)
    owner.AnimState:OverrideSymbol("swap_object", NAME, "swap_tool")
    owner.AnimState:Show("ARM_carry")
    owner.AnimState:Hide("ARM_normal")
end

local function OnUnequip(_, owner)
    owner.AnimState:Hide("ARM_carry")
    owner.AnimState:Show("ARM_normal")
end

local function MakeTool(prefab, max_uses, efficiency)
    local function fn()
        local inst = CreateEntity()
        inst.entity:AddTransform()
        inst.entity:AddAnimState()
        inst.entity:AddNetwork()
        MakeInventoryPhysics(inst)

        inst.AnimState:SetBank(NAME)
        inst.AnimState:SetBuild(NAME)
        inst.AnimState:PlayAnimation("idle")

        inst:AddTag("tool")
        inst:AddTag("sharp")
        inst:AddTag("show_broken_ui")
        for _, spec in ipairs(WORK) do inst:AddTag(spec.action.id .. "_tool") end
        MakeInventoryFloatable(inst, "med", .06, .75)

        inst.entity:SetPristine()
        if not TheWorld.ismastersim then return inst end

        inst:AddComponent("inspectable")
        inst:AddComponent("inventoryitem")
        inst.components.inventoryitem.atlasname = ATLAS
        inst.components.inventoryitem.imagename = NAME

        inst:AddComponent("tool")
        inst:AddComponent("finiteuses")
        local uses = inst.components.finiteuses
        uses:SetMaxUses(max_uses)
        uses:SetUses(max_uses)
        for _, spec in ipairs(WORK) do
            inst.components.tool:SetAction(spec.action, efficiency)
            uses:SetConsumption(spec.action, spec.cost)
        end

        inst:AddComponent("equippable")
        inst.components.equippable.equipslot = EQUIPSLOTS.HANDS
        inst.components.equippable.restrictedtag = "lumine"
        inst.components.equippable:SetOnEquip(OnEquip)
        inst.components.equippable:SetOnUnequip(OnUnequip)
        Durability.Install(inst, prefab)
        MakeHauntableLaunch(inst)
        return inst
    end

    return Prefab(prefab, fn, assets)
end

return MakeTool(NAME, 200, 1), MakeTool("lumine_travel_multitool_refined", 300, TUNING.MOONGLASSAXE.EFFECTIVENESS)
