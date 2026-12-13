local RepairData = require("lumine_gear_repair_data")
local Durability = require("lumine_gear_durability")

local function FindKit(container, holder, kit)
    if not container then return end
    for slot = 1, container:GetNumSlots() do
        local item = container:GetItemInSlot(slot)
        local inventoryitem = item and item.components.inventoryitem
        if item and item:IsValid() and item.prefab == kit.prefab and inventoryitem and inventoryitem.owner == holder
            and item.components.forgerepair and item.components.forgerepair.repairmaterial == kit.material then
            local uses, stack = item.components.finiteuses, item.components.stackable
            if (not uses or uses:GetUses() >= 1) and (not stack or stack:StackSize() >= 1) then return item end
        end
    end
end

local AutoRepair = Class(function(self, inst)
    self.inst = inst
    self.pending = {}
end)

function AutoRepair:SetEnabled(enabled)
    if enabled then self.inst:RemoveTag(Durability.DISABLED_TAG)
    else self.inst:AddTag(Durability.DISABLED_TAG) end
end

function AutoRepair:CanRepair()
    local owner = self.inst
    return owner:IsValid() and not owner:HasAnyTag(Durability.DISABLED_TAG, "playerghost", "INLIMBO")
        and owner.components.health ~= nil and not owner.components.health:IsDead()
end

function AutoRepair:Queue(item, slot, token, allow_repair)
    self.pending[#self.pending + 1] = {item = item, slot = slot, token = token, repair = allow_repair}
    if not self.task then self.task = self.inst:DoTaskInTime(0, function() self:Flush() end) end
end

function AutoRepair:TryRepair(entry)
    local owner, item = self.inst, entry.item
    local inventory = owner.components.inventory
    if not entry.repair or not self:CanRepair() or not item:IsValid()
        or item._lumine_pending_break ~= entry.token
        or inventory:GetEquippedItem(entry.slot) ~= item or item.components.inventoryitem.owner ~= owner then
        return
    end
    local required = RepairData.BY_GEAR[item.prefab]
    if not required then return end
    local kit = FindKit(inventory, owner, required)
    if not kit then
        local backpack = inventory:GetOverflowContainer()
        if backpack and backpack.inst.components.inventoryitem and backpack.inst.components.inventoryitem.owner == owner then
            kit = FindKit(backpack, backpack.inst, required)
        end
    end
    if kit then item.components.forgerepairable:Repair(owner, kit) end
end

function AutoRepair:Flush()
    if self.task then self.task:Cancel() self.task = nil end
    if #self.pending == 0 then return end
    local pending = self.pending
    self.pending = {}
    -- Inventory:ApplyDamage iterates damaged armor in arbitrary order.
    for _, slot in ipairs({EQUIPSLOTS.BODY, EQUIPSLOTS.HEAD, EQUIPSLOTS.HANDS}) do
        for _, entry in ipairs(pending) do
            if entry.slot == slot then self:TryRepair(entry) end
        end
    end
    for _, entry in ipairs(pending) do
        Durability.FinishBreak(entry.item, self.inst, entry.slot, entry.token)
    end
end

function AutoRepair:OnSave()
    return self.inst:HasTag(Durability.DISABLED_TAG) and {disabled = true} or nil
end

function AutoRepair:OnLoad(data)
    self:SetEnabled(not data.disabled)
end

return AutoRepair
