-- Exported with the handbook by tools/build-paimon-knowledge.py.
local Crafting = require("paimon/advisor_crafting")
local Query = require("paimon/advisor_query")
local BossWorld = require("paimon/boss_world")
local AnswerEvidence = require("paimon/answer_evidence")
local Rules = require("paimon/advisor_rules")

local B = {
    protocol_version = 2,
    analysis_version = 3,
    ai_context_version = 6,
    answer_generation = AnswerEvidence,
    max_bytes = 12288,
    lifetime = 12,
    bundle_goal = Query.BUNDLE,
    bundle_limit = Query.LIMIT,
    tools = {
        get_progress = {version = 1, scope = "goal", output = "progress"},
        get_route_summary = {version = 3, scope = "routes", output = "routes"},
        get_inventory = {version = 2, scope = "goal", output = "materials"},
        get_recipe_path = {version = 2, scope = "upgrade", output = "recipe"},
        get_preconditions = {version = 2, scope = "goal", output = "preconditions"},
        get_query_evidence = {version = 1, scope = "query", output = "query_evidence"},
        get_question_evidence = {version = 1, scope = "bundle", output = "question_evidence"},
        search_guide = {version = 1, scope = "knowledge", output = "references"},
    },
}

function B.QueryView(advisor, query)
    if query.parts then
        local evidence = {goal = query.goal, parts = {}}
        for index, part in ipairs(query.parts) do
            if part.intent == "compare" then
                evidence.parts[index] = {goal = "routes", intent = part.intent, routes = advisor:RouteSummary().routes}
            elseif part.intent == "tracking" then
                local tracked = Rules.GOALS[advisor.goal] and advisor.goal or nil
                evidence.parts[index] = {goal = "tracking", intent = "tracking", tracked = tracked,
                    paused = tracked ~= nil and advisor.pause == true}
            else
                evidence.parts[index] = B.QueryView(advisor, part).evidence
            end
        end
        return {id = query.goal, query = query, evidence = evidence}
    end
    if query.route then
        local result = B.Read("get_preconditions", advisor:JourneyView(query.route, query.exclude))
        local kind, id = Query.Source(Query.TARGETS["query_" .. query.route], result.progress)
        local reference = {source_id = kind .. "/" .. id, jump = {kind = kind, id = id}}
        return {id = query.route, query = query, preconditions = result,
            inventory = {goal = query.route, materials = result.materials},
            evidence = {goal = query.route, intent = query.intent, progress = result.progress,
                materials = result.materials, reference = reference}}
    end
    local spec = Query.TARGETS[query.goal]
    local evidence = {goal = query.goal, intent = query.intent}
    if spec.kind == "summon" and query.intent == "world" then
        local site, ingredients = advisor:BossSummonFacts(query.goal, query.exclude and query.exclude.camp)
        for _, part in ipairs(ingredients) do
            part.item, part.equipped = part.id, part.held
            part.id, part.held, part.usable = nil, nil, nil
        end
        evidence.site = site
        evidence.materials = #ingredients > 0 and ingredients or nil
    elseif spec.kind == "item" and query.intent == "materials" then
        evidence.item = Query.ReadItem(advisor, spec, query)
    elseif spec.kind == "recipe" then
        local view = advisor:GoalView(spec.route)
        evidence.recipe = B.Read("get_recipe_path", view)
        local parents = view.craft and view.craft.parents
        evidence.recipe.readiness = Crafting.Readiness(parents and parents[1] or view.facts, view.recorded)
    elseif spec.kind == "route" and query.intent == "progress" then
        evidence.progress = B.Read("get_progress", advisor:JourneyView(spec.route))
    elseif spec.mutation_tuning and query.intent == "world" then
        evidence.boss_world = BossWorld.Read(advisor, spec)
    end
    local kind, id = Query.Source(spec, evidence.progress)
    evidence.reference = kind and {source_id = kind .. "/" .. id, jump = {kind = kind, id = id}} or nil
    return {id = query.goal, query = query, evidence = evidence}
end

function B.Read(name, view)
    local spec = B.tools[name]
    if view.query and view.query.parts then
        return name == "get_question_evidence" and view.evidence or nil
    end
    if view.preconditions then
        if name == "get_progress" then return view.preconditions.progress end
        if name == "get_preconditions" then return view.preconditions end
        if name == "get_inventory" then return view.inventory end
        return
    end
    if view.query then return name == "get_query_evidence" and view.evidence or nil end
    if not spec or spec.scope == "routes" or spec.scope == "knowledge"
        or spec.scope == "query" or spec.scope == "bundle"
        or (spec.scope == "upgrade" and view.id ~= "upgrade") then return end
    local progress = {goal = view.id, title = view.title, step = view.step, confirmed = view.recorded == true}
    if view.guide then
        local kind = view.guide_kind or (view.boss and view.step == "challenge_boss" and "boss" or "chapter")
        progress.guide_source = kind .. "/" .. view.guide
    end
    local route = view.journey
    if route then
        progress.title = route.title
        progress.detail = route.text
        progress.source = route.source
        if route.statuses then
            progress.route_state = route.statuses[view.id == "journey_lunar" and 1 or 2]
        end
        if route.previous then
            progress.previous_day = route.previous.day
            progress.previous_title = route.previous.title
        end
    end
    if name == "get_progress" then return progress end
    local materials = {}
    local crafting = view.id == "upgrade"
    local action
    if crafting then
        action = {step = view.step, item = view.hint_item, name = view.facts.name, station = view.facts.station}
    end
    local function Add(part)
        materials[#materials + 1] = {
            item = part.id, name = part.name, required = part.required,
            carried = part.carried, equipped = part.held, camp = part.camp,
            declared = part.declared, last_seen = part.last_seen, last_day = part.last_day,
            need = Crafting.MaterialNeed(part, crafting),
        }
    end
    for _, part in ipairs(view.facts.ingredients or {}) do
        if action and part.id == action.item then Add(part); break end
    end
    for _, part in ipairs(view.facts.ingredients or {}) do
        if #materials >= 5 then break end
        if not action or part.id ~= action.item then Add(part) end
    end
    local result = {goal = view.id}
    if action then result.recipe_action = action end
    if #materials > 0 then result.materials = materials end
    if name == "get_preconditions" then result.progress = progress end
    if name == "get_recipe_path" then
        result.step, result.station, result.recipe = view.step, view.facts.station, view.facts.recipe
        local parents = {}
        for index, parent in ipairs(view.craft and view.craft.parents or {}) do
            if index > 4 then break end
            parents[index] = parent.recipe
        end
        if #parents > 0 then result.parents = parents end
    end
    return result
end

return B
