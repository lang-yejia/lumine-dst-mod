local RepairData = require("lumine_gear_repair_data")
local icon = RepairData.ICON
local atlas = "images/inventoryimages/" .. icon .. ".xml"
local assets = {
    Asset("ANIM", "anim/" .. icon .. ".zip"),
    Asset("ATLAS", atlas),
    Asset("IMAGE", "images/inventoryimages/" .. icon .. ".tex"),
}

local function MakeKit(kit)
    local function fn()
        local inst = CreateEntity()
        inst.entity:AddTransform()
        inst.entity:AddAnimState()
        inst.entity:AddNetwork()
        MakeInventoryPhysics(inst)
        inst.AnimState:SetBank(icon)
        inst.AnimState:SetBuild(icon)
        inst.AnimState:PlayAnimation("idle")
        if kit.tint then inst.AnimState:SetMultColour(unpack(kit.tint)) end
        MakeInventoryFloatable(inst, "small", .09, .85)
        inst.entity:SetPristine()
        if not TheWorld.ismastersim then return inst end

        inst:AddComponent("inspectable")
        inst:AddComponent("inventoryitem")
        inst.components.inventoryitem.atlasname = atlas
        inst.components.inventoryitem.imagename = icon
        inst:AddComponent("stackable")
        inst.components.stackable.maxsize = TUNING.STACK_SIZE_LARGEITEM
        inst:AddComponent("forgerepair")
        inst.components.forgerepair:SetRepairMaterial(kit.material)
        inst.components.forgerepair:SetOnRepaired(function(_, _, doer)
            if doer then doer:PushEvent("repair") end
        end)
        MakeHauntableLaunch(inst)
        return inst
    end

    return Prefab(kit.prefab, fn, assets)
end

local prefabs = {}
for _, kit in ipairs(RepairData.KITS) do prefabs[#prefabs + 1] = MakeKit(kit) end
return unpack(prefabs)
