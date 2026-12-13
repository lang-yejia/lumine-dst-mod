local Rules = require("paimon/advisor_rules")
local Crafting = require("paimon/advisor_crafting")
local F = {}

function F.Name(id)
    return STRINGS.NAMES[id:upper()] or id
end

local function Equipped(inv, prefab)
    local count = 0
    for _, slot in pairs(EQUIPSLOTS) do
        local item = inv:GetEquippedItem(slot)
        if item and item.prefab == prefab and not item:HasTag("nocrafting") then
            count = count + (item.components.stackable and item.components.stackable:StackSize() or 1)
        end
    end
    return count
end

function F.Recipe(player, id)
    local builder, inv = player.components.builder, player.components.inventory
    local recipe = GetValidRecipe(id)
    if not builder or not inv or not recipe then return {available = false, recipe = id, name = F.Name(id)} end

    local ingredients = {}
    for _, part in ipairs(recipe.ingredients) do
        local required = math.max(1, RoundBiasedUp(part.amount * builder.ingredientmod))
        local _, usable = inv:Has(part.type, required, true)
        local _, carried = inv:Has(part.type, required, false)
        ingredients[#ingredients + 1] = {
            id = part.type, name = F.Name(part.type), required = required,
            usable = usable or 0, carried = carried or 0, held = Equipped(inv, part.type),
        }
    end
    local science = recipe.level.SCIENCE or 0
    local ancient, celestial, magic = recipe.level.ANCIENT or 0, recipe.level.CELESTIAL or 0, recipe.level.MAGIC or 0
    local station = celestial >= 3 and "完整天体祭坛"
        or celestial > 0 and "天体祭坛"
        or ancient >= 4 and "完整远古伪科学站"
        or ancient > 0 and "远古伪科学站"
        or magic >= 3 and "暗影操纵器" or magic > 0 and "灵子分解器"
        or science >= 2 and "炼金引擎" or science == 1 and "科学机器" or nil
    return {
        available = true, recipe = id, name = F.Name(id), product = recipe.product,
        station = station,
        eligible = builder:CanLearn(id), known = builder:KnowsRecipe(recipe),
        prototype = CanPrototypeRecipe(recipe.level, builder.accessible_tech_trees),
        has_materials = builder:HasIngredients(recipe), ingredients = ingredients,
        owned = inv:Has(recipe.product, 1) or Equipped(inv, recipe.product) > 0,
    }
end

function F.CraftingTree(player, root)
    local recipes, materials, seen = {[root.recipe] = root}, {}, {}
    local function Expand(facts)
        for _, part in ipairs(facts.ingredients or {}) do
            if not seen[part.id] then
                seen[part.id] = true
                materials[#materials + 1] = part
            end
            if Crafting.INTERMEDIATE[part.id] and not recipes[part.id] then
                local child = F.Recipe(player, part.id)
                recipes[part.id] = child
                Expand(child)
            end
        end
    end
    Expand(root)
    return recipes, materials
end

function F.Evidence(player, prefab)
    local inv = player.components.inventory
    local carried = 0
    if inv then
        local _, count = inv:Has(prefab, 1, false)
        carried = count or 0
    end
    return {available = inv ~= nil, ingredients = {{
        id = prefab, name = F.Name(prefab), required = 1, carried = carried, usable = carried, held = 0,
    }}}
end

local function IsLight(item)
    local fuel = item and item.components.fueled
    return fuel ~= nil and not fuel:IsEmpty() and not item:HasTag("broken")
end

function F.HasLight(player)
    local inv = player.components.inventory
    if not inv then return false end
    for _, id in ipairs(Rules.LIGHTS) do
        for _, slot in pairs(EQUIPSLOTS) do
            local item = inv:GetEquippedItem(slot)
            if item and item.prefab == id and IsLight(item) then return true end
        end
        if inv:FindItem(function(item) return item.prefab == id and IsLight(item) end) then return true end
    end
    return false
end

function F.HasFood(player)
    local inv, eater = player.components.inventory, player.components.eater
    return inv ~= nil and eater ~= nil and inv:FindItem(function(item)
        return item.components.edible ~= nil and eater:CanEat(item)
    end) ~= nil
end

function F.InLight(player)
    if TheWorld.state.phase == "night" or TheWorld:HasTag("cave") then return player:IsInLight() end
    -- Daylight does not mean camp lighting is prepared for night.
    local x, y, z = player.Transform:GetWorldPosition()
    for _, fire in ipairs(TheSim:FindEntities(x, y, z, 6, {"fire"}, {"INLIMBO"})) do
        if (fire.prefab == "campfire" or fire.prefab == "firepit" or fire.prefab == "coldfire"
                or fire.prefab == "coldfirepit") and fire.components.burnable
            and fire.components.burnable:IsBurning() then return true end
    end
    return false
end

return F
