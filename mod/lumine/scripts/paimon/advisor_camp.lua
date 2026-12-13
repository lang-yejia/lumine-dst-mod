local M = {RADIUS = 16, PREFAB = "lumine_advisor_camp"}
local CHESTS = {treasurechest = true, dragonflychest = true, icebox = true}
local OMIT = {"INLIMBO", "FX", "NOCLICK", "CLASSIFIED", "player"}

function M.Shard()
    return tostring(TheShard and TheShard:GetShardId() or "local")
end

function M.Day()
    local cycles = TheWorld.state and TheWorld.state.cycles
    if type(cycles) == "number" and cycles >= 0 and cycles < 1000000 and cycles % 1 == 0 then
        return cycles + 1
    end
end

function M.History(advisor, key)
    local history = advisor.camp_history and advisor.camp_history[key]
    local day = M.Day()
    if type(history) == "table" and history.shard == advisor.camp_shard and type(history.counts) == "table"
        and day and type(history.day) == "number" and history.day >= 1 and history.day <= day and history.day % 1 == 0 then
        return history
    end
end

local function InRange(marker, ent)
    return ent:IsValid() and not ent:HasTag("INLIMBO")
        and marker:GetDistanceSqToInst(ent) <= M.RADIUS * M.RADIUS
end

local function Chest(owner, ent)
    local container = CHESTS[ent.prefab] and ent.components.container
    if container and container.canbeopened and not container.readonlycontainer
        and not container:IsRestricted(owner) then
        return container
    end
end

local function Count(item)
    return item.components.stackable and item.components.stackable:StackSize() or 1
end

local function Ground(ent)
    local item = ent.components.inventoryitem
    return item and item.owner == nil
end

local function RecordCraftItem(craft_items, item, location, amount)
    if item:HasTag("nocrafting") then return end
    local locations = craft_items[item.prefab] or {}
    locations[location] = (locations[location] or 0) + amount
    craft_items[item.prefab] = locations
end

function M.Contains(owner, marker, ent, prefab)
    if not (marker and ent and InRange(marker, ent)) then return false end
    local container = Chest(owner, ent)
    if container then return container:Has(prefab, 1) end
    return ent.prefab == prefab and Ground(ent) == true
end

function M.Read(owner, marker, wanted)
    local stock, sources, watched, craft_items = {}, {}, {}, {}
    local x, y, z = marker.Transform:GetWorldPosition()
    for _, ent in ipairs(TheSim:FindEntities(x, y, z, M.RADIUS + .1, nil, OMIT)) do
        if InRange(marker, ent) then
            local container = Chest(owner, ent)
            local matches = {}
            if container then
                watched[ent] = true
                for slot = 1, container:GetNumSlots() do
                    local item = container:GetItemInSlot(slot)
                    if item and item:IsValid() and wanted[item.prefab] then
                        watched[item] = true
                        local amount = Count(item)
                        matches[item.prefab] = (matches[item.prefab] or 0) + amount
                        RecordCraftItem(craft_items, item, ent, amount)
                    end
                end
            elseif wanted[ent.prefab] and Ground(ent) then
                watched[ent] = true
                local amount = Count(ent)
                matches[ent.prefab] = amount
                RecordCraftItem(craft_items, ent, ent, amount)
            end
            for prefab, amount in pairs(matches) do
                stock[prefab] = (stock[prefab] or 0) + amount
                if not sources[prefab] or ent.GUID < sources[prefab].GUID then sources[prefab] = ent end
            end
        end
    end
    return stock, sources, watched, craft_items
end

function M.CraftStock(owner, locations)
    local inventory = owner.components.inventory
    local opened = inventory and inventory.opencontainers
    local count, source = 0, nil
    for ent, amount in pairs(locations or {}) do
        local container = ent.components.container
        -- The builder already counts accessible open containers as ingredients.
        if ent:IsValid() and not (opened and opened[ent] and container and not container.excludefromcrafting) then
            count = count + amount
            if not source or ent.GUID < source.GUID then source = ent end
        end
    end
    return count, source
end

return M
