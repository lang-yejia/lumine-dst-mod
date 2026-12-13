local RepairData = require("lumine_gear_repair_data")
local M = {DISABLED_TAG = "lumine_auto_repair_disabled"}
local BROKEN_RESTRICTION = "lumine_broken_gear"

local function MarkBroken(inst, broken)
    local equip = inst.components.equippable
    if broken then
        inst:AddTag("broken")
        inst._lumine_intact_equip = {tag = equip.restrictedtag, speed = equip.walkspeedmult}
        equip.restrictedtag = BROKEN_RESTRICTION
        equip.walkspeedmult = nil
        if inst.components.weapon then
            inst:RemoveTag("weapon")
            inst:RemoveTag("lumine_sword")
        end
    else
        inst:RemoveTag("broken")
        equip.restrictedtag = inst._lumine_intact_equip.tag
        equip.walkspeedmult = inst._lumine_intact_equip.speed
        inst._lumine_intact_equip = nil
        inst._lumine_pending_break = nil
        if inst.components.weapon then
            inst:AddTag("weapon")
            inst:AddTag("lumine_sword")
        end
    end
    local tool = inst.components.tool
    if tool then
        for action in pairs(tool.actions) do
            local tag = action.id .. "_tool"
            if broken then inst:RemoveTag(tag) else inst:AddTag(tag) end
        end
    end
    local owner = inst.components.inventoryitem.owner
    local journey = owner and owner.components.luminejourney
    if journey and equip:IsEquipped() then journey:ApplySwordSkill() end
end

function M.FinishBreak(item, owner, slot, token)
    if not item:IsValid() or item._lumine_pending_break ~= token then return end
    item._lumine_pending_break = nil
    local inv = owner:IsValid() and owner.components.inventory
    if inv and inv:GetEquippedItem(slot) == item and item.components.inventoryitem.owner == owner then
        local unequipped = inv:Unequip(slot, false, true)
        if unequipped then
            -- A previously opened world chest must not become the stow destination.
            if unequipped.prevcontainer then
                unequipped.prevcontainer, unequipped.prevslot = nil, nil
            end
            inv:GiveItem(unequipped, nil, owner:GetPosition())
        end
    end
end

local function DeferBreak(inst, owner, allow_repair)
    if not owner or not owner.components.inventory then return end
    local slot = inst.components.equippable.equipslot
    local token = {}
    inst._lumine_pending_break = token
    local auto = owner.components.lumineautorepair
    if auto then
        auto:Queue(inst, slot, token, allow_repair)
    else
        inst:DoTaskInTime(0, function() M.FinishBreak(inst, owner, slot, token) end)
    end
end

local function OnFinished(inst)
    -- Armor also calls OnFinished for repeated writes of zero.
    if inst:HasTag("broken") then return end
    MarkBroken(inst, true)
    if inst.components.equippable:IsEquipped() then
        DeferBreak(inst, inst.components.inventoryitem.owner, true)
    end
end

function M.Install(inst, prefab)
    local components = inst.components
    local equip, uses, armor, weapon = components.equippable, components.finiteuses, components.armor, components.weapon
    local is_restricted, is_restricted_from_load, equip_fn = equip.IsRestricted, equip.IsRestricted_FromLoad, equip.onequipfn
    function equip:IsRestricted(owner)
        return inst:HasTag("broken") or is_restricted(self, owner)
    end
    function equip:IsRestricted_FromLoad(owner)
        -- Recover a zero-durability item if a snapshot caught it in the equip slot.
        -- OnEquip below moves it out of the slot without triggering a repair.
        return not inst:HasTag("broken") and is_restricted_from_load(self, owner)
    end
    equip:SetOnEquip(function(item, owner, from_ground)
        if item:HasTag("broken") then
            DeferBreak(item, owner, false)
        elseif equip_fn then
            equip_fn(item, owner, from_ground)
        end
    end)

    if uses then
        local set_uses = uses.SetUses
        function uses:SetUses(value)
            return set_uses(self, math.clamp(value, 0, self.total))
        end
        uses:SetOnFinished(OnFinished)
    end

    if weapon and uses then
        local get_damage, on_attack = weapon.GetDamage, weapon.OnAttack
        function weapon:GetDamage(...)
            if uses:GetUses() == 0 then return 0 end
            return get_damage(self, ...)
        end
        function weapon:OnAttack(...)
            if uses:GetUses() > 0 then return on_attack(self, ...) end
        end
    elseif armor then
        armor:SetKeepOnFinished(true)
        armor:SetOnFinished(OnFinished)
        local get_absorption = armor.GetAbsorption
        function armor:GetAbsorption(...)
            if self.condition > 0 then return get_absorption(self, ...) end
        end
    end

    -- Both native manual REPAIR and the auto queue use this component and kit.
    inst:AddComponent("forgerepairable")
    inst.components.forgerepairable:SetRepairMaterial(RepairData.BY_GEAR[prefab].material)
    inst:ListenForEvent("percentusedchange", function(item, data)
        if data.percent > 0 and item:HasTag("broken") then MarkBroken(item, false) end
    end)
end

return M
