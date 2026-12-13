local M = {}

-- Only expand recipes that belong to the folding-tool route. The recipe
-- registry supplies the quantities, ingredients and native technology rules.
M.INTERMEDIATE = {
    lumine_travel_multitool = true,
    goldenaxe = true,
    goldenpickaxe = true,
    goldenshovel = true,
    multitool_axe_pickaxe = true,
    carpentry_blade_moonglass = true,
    thulecite = true,
    nightmarefuel = true,
}

local GUIDES = {
    multitool_axe_pickaxe = "ancient_altar",
    thulecite = "ancient_altar",
    thulecite_pieces = "ancient_altar",
    carpentry_blade_moonglass = "lunar",
    moonglass = "lunar",
    moonbutterfly = "lunar",
}

local SOURCES = {
    twigs = "采集树苗。",
    goldnugget = "开采含金矿石。",
    marble = "开采大理石树或雕像。",
    pigskin = "检查猪皮库存，或击败猪人获取。",
    thulecite_pieces = "在洞穴遗迹寻找铥矿碎片。",
    moonglass = "在月岛采集月光玻璃。",
    moonbutterfly = "在月岛用捕虫网捕捉月蛾。",
    petals_evil = "采摘恶魔花。噩梦燃料也可由暗影生物掉落。",
}

local PRIORITY = {equipped = 1, retrieve_camp = 2, ready = 3, retrieve_declared = 4,
    technology = 5, materials = 6, ineligible = 7, unknown = 8}

function M.MaterialNeed(part, crafting)
    local available, stored = part.carried, part.camp
    if crafting then available, stored = part.usable, part.camp_fetch end
    local missing = math.max(0, part.required - (available or 0))
    local unequip = math.min(missing, part.held or 0)
    local fetch = math.min(missing - unequip, stored or 0)
    return {missing = missing, unequip = unequip, fetch = fetch,
        remaining = missing - unequip - fetch, camp_known = stored ~= nil}
end

local function PlanStep(facts, step, item, required)
    return {
        step = step, recipe = facts.recipe, item = item, amount = required,
        chain = facts.recipe and {facts.recipe} or {},
        guide = GUIDES[item] or GUIDES[facts.recipe], source = SOURCES[item],
    }
end

local function ChooseRecipe(facts, recipes, visiting)
    if not facts.available then return PlanStep(facts, "unknown") end
    if not facts.eligible then return PlanStep(facts, "ineligible") end
    if facts.has_materials then
        return PlanStep(facts, (facts.known or facts.prototype) and "ready" or "technology")
    end

    visiting[facts.recipe] = true
    local best
    for _, part in ipairs(facts.ingredients) do
        local need = M.MaterialNeed(part, true)
        if need.missing > 0 then
            local choice
            local child = recipes[part.id]
            if need.unequip > 0 then
                choice = PlanStep(facts, "equipped", part.id, need.unequip)
            elseif need.fetch > 0 then
                choice = PlanStep(facts, "retrieve_camp", part.id, need.fetch)
            elseif part.declared and part.planned >= part.required then
                choice = PlanStep(facts, "retrieve_declared", part.id, need.remaining)
            elseif child and child.available and child.eligible and not visiting[child.recipe] then
                choice = ChooseRecipe(child, recipes, visiting)
                table.insert(choice.chain, 1, facts.recipe)
            else
                choice = PlanStep(facts, "materials", part.id, need.remaining)
            end
            if choice.recipe == facts.recipe then choice.need = need end
            if not best or PRIORITY[choice.step] < PRIORITY[best.step] then best = choice end
        end
    end
    visiting[facts.recipe] = nil
    return best or PlanStep(facts, "materials")
end

function M.Plan(facts, recipes, complete)
    if complete then return PlanStep(facts, "complete") end
    if facts.owned then return PlanStep(facts, "owned") end
    return ChooseRecipe(facts, recipes or {}, {})
end

function M.Readiness(facts, completed)
    local result = {name = facts.name, station = facts.station}
    if completed then result.state = "complete"
    elseif facts.owned then result.state = "owned"
    elseif not facts.available then result.state = "unknown"
    elseif not facts.eligible then result.state = "ineligible"
    else
        result.technology = (facts.known or facts.prototype) and "ready" or "missing"
        result.state = facts.has_materials and (result.technology == "ready" and "ready" or "technology") or "blocked"
        if result.state == "blocked" then
            for _, part in ipairs(facts.ingredients) do
                local need = M.MaterialNeed(part, true)
                if need.missing > 0 then
                    result.shortages = result.shortages or {}
                    result.shortages[#result.shortages + 1] = {item = part.id, name = part.name,
                        amount = need.missing, unequip = need.unequip, fetch = need.fetch}
                end
            end
        end
    end
    return result
end

return M
