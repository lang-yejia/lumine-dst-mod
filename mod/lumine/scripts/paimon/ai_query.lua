local Query = require("paimon/advisor_query")

local M = {}
local ROUTES = {journey_lunar = true, journey_shadow = true}
local VIEWS = {mechanism = "guide", where = "where", fight = "fight", prep = "prep"}
local SCOPES = {carried = true, camp = true, both = true}
local READS = {
    guide = {target = true, view = true},
    world = {target = true, view = true, guide = true, forecast = true, camp = true},
    progress = {target = true},
    materials = {target = true, scope = true},
    compare_routes = {},
    tracking = {},
    recipe = {target = true},
}

local function ValidParameters(read)
    return (read.view == nil or VIEWS[read.view]) and (read.scope == nil or SCOPES[read.scope])
        and (read.guide == nil or type(read.guide) == "boolean")
        and (read.forecast == nil or type(read.forecast) == "boolean")
        and (read.camp == nil or type(read.camp) == "boolean")
end

local function Bind(read, context)
    local fields = type(read) == "table" and READS[read.tool]
    if not fields then return end
    for key in pairs(read) do
        if key ~= "tool" and not fields[key] then return end
    end
    if read.tool == "compare_routes" then
        return {goal = "routes", intent = "compare", focused = context}
    elseif read.tool == "tracking" then
        return {goal = "tracking", intent = "tracking"}
    end
    local route = ROUTES[read.target] and read.target or nil
    local goal = route and "query_" .. route or read.target
    local spec = Query.TARGETS[goal]
    if not spec or not ValidParameters(read) or read.camp == true and spec.kind ~= "summon"
        or (read.view ~= nil and read.view ~= "mechanism" and spec.kind ~= "guide") then return end
    if read.tool == "progress" or read.tool == "materials" then
        if route and read.scope ~= "camp" then
            return {goal = goal, route = route, intent = read.tool, action = read.tool,
                exclude = read.scope == "carried" and {camp = true} or nil}
        end
        if read.tool == "materials" and spec.kind == "item" then
            local scope = read.scope
            return {goal = goal, intent = "materials", action = scope == "camp" and "camp" or "count",
                exclude = scope == "camp" and {carried = true, guide = true, world = true}
                    or scope == "carried" and {camp = true, guide = true, world = true} or nil}
        end
    elseif read.tool == "world" and (spec.kind == "guide" or spec.kind == "summon") then
        local action = VIEWS[read.view] or "guide"
        local show_guide = read.guide ~= false and (read.guide == true or read.view ~= nil)
        local exclude
        if not show_guide then
            exclude = {guide = true, prep = true}
        elseif action ~= "guide" then
            exclude = {mechanism = true, prep = action ~= "prep"}
        end
        if spec.kind == "summon" and read.camp ~= true then
            exclude = exclude or {}
            exclude.camp = true
        end
        return {goal = goal, intent = "world", action = action, forecast = read.forecast, exclude = exclude}
    elseif read.tool == "guide" and spec.kind ~= "recipe" then
        local action = VIEWS[read.view] or "guide"
        return {goal = goal, intent = "guide", action = action,
            exclude = action ~= "guide" and {mechanism = true, prep = action ~= "prep"} or nil}
    elseif read.tool == "recipe" and spec.kind == "recipe" then
        return {goal = goal, intent = "recipe", action = "recipe"}
    end
end

function M.Clarification(text, options)
    if options == nil then return text end
    if type(options) ~= "table" or #options < 2 or #options > Query.LIMIT then return end
    local names, seen, first = {}, {}, options[1]
    for index in pairs(options) do
        if type(index) ~= "number" or index % 1 ~= 0 or index < 1 or index > #options then return end
    end
    for index = 1, #options do
        local choice = options[index]
        local part = Bind(choice)
        if not part or type(choice.target) ~= "string" or seen[choice.target] or choice.tool ~= first.tool then return end
        for field in pairs(READS[choice.tool]) do
            if field ~= "target" and choice[field] ~= first[field] then return end
        end
        seen[choice.target] = true
        local spec = Query.TARGETS[part.goal]
        names[index] = index .. ". " .. spec.aliases[1]
    end
    return "你想先查哪一个？" .. table.concat(names, "  ")
end

function M.Pending(value)
    if type(value) ~= "table" or value.task ~= nil and value.options ~= nil then return end
    for key in pairs(value) do
        if key ~= "clarify" and key ~= "task" and key ~= "options" then return end
    end
    if type(value.clarify) ~= "string" or #value.clarify > 240 or not value.clarify:find("%S")
        or value.clarify:find("[%z\1-\31]") then return end
    local text = M.Clarification(value.clarify, value.options)
    if type(text) ~= "string" or #text == 0 or #text > 240 or not text:find("%S") or text:find("[%z\1-\31]") then return end
    if value.task ~= nil then
        local task = value.task
        local allowed = type(task) == "table" and READS[task.tool]
        if not allowed or not allowed.target or task.target ~= nil or not ValidParameters(task) then return end
        for key in pairs(task) do
            if key ~= "tool" and not allowed[key] then return end
        end
    end
    return {clarify = text, options = value.options, task = value.task}
end

function M.Bind(plan, context)
    if type(plan) ~= "table" or type(plan.reads) ~= "table" or #plan.reads < 1 or #plan.reads > Query.LIMIT then return end
    for key in pairs(plan) do
        if key ~= "reads" and key ~= "rank" and key ~= "pending" then return end
    end
    local pending = plan.pending and M.Pending(plan.pending)
    if plan.pending ~= nil and (not pending or plan.rank ~= nil) then return end
    local parts = {}
    for index, read in pairs(plan.reads) do
        if type(index) ~= "number" or index % 1 ~= 0 or index < 1 or index > #plan.reads then return end
        parts[index] = Bind(read, context)
        if not parts[index] then return end
    end
    local comparisons = {}
    if plan.rank ~= nil then
        local rank, goals, seen = plan.rank, {}, {}
        if type(rank) ~= "table" or (rank.metric ~= "camp" and rank.metric ~= "carried" and rank.metric ~= "missing")
            or (rank.order ~= "min" and rank.order ~= "max") or #parts < 2 then return end
        for key in pairs(rank) do
            if key ~= "metric" and key ~= "order" then return end
        end
        for _, part in ipairs(parts) do
            local exclude = part.exclude or {}
            if part.intent ~= "materials" or part.route or seen[part.goal]
                or (rank.metric == "camp" and exclude.camp) or (rank.metric ~= "camp" and exclude.carried) then return end
            seen[part.goal] = true
            goals[#goals + 1] = part.goal
            if rank.metric == "missing" then exclude.world = nil end
        end
        comparisons[1] = {metric = rank.metric, lowest = rank.order == "min", goals = goals}
    end
    return {goal = Query.BUNDLE, intent = "compound", parts = parts, notes = {}, stock_comparisons = comparisons}, pending
end

return M
