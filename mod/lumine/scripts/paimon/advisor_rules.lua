local Progress = require("lumine_progression")
local Crafting = require("paimon/advisor_crafting")
local Journey = require("paimon/advisor_journey")

local R = {VERSION = 3, DEFAULT = Journey.DEFAULT, MAX_DECLARATION = 999, BOSSES = {}}

R.GOALS = {
    upgrade = {title = "精制旅人折叠工具", tab = "工具升级", recipe = "lumine_travel_multitool_refined"},
    first_night = {title = "度过第一夜", tab = "第一夜", recipe = "torch", guide = "night"},
    caves = {title = "第一次下洞", tab = "下洞准备", recipe = "torch", guide = "cave", landmark = "cave"},
    ruins = {title = "寻找远古祭坛", tab = "远古祭坛", recipe = "torch", guide = "ancient_altar", landmark = "ruins"},
}
R.ORDER = {}
R.LIGHTS = { "torch", "lantern", "minerhat" }

local TERMS = {
    upgrade = {"折叠工具", "精制", "锯片", "多用斧镐", "multitool", "upgrade"},
    first_night = {"第一夜", "夜晚", "火把", "天黑", "照明", "first night", "dark"},
    caves = {"下洞", "洞穴", "地下", "cave"},
    ruins = {"遗迹", "祭坛", "远古", "ruins"},
}
local function BossGoal(boss, name, aliases)
    local evidence = Progress.EVIDENCE[boss]
    assert(Progress.BOSS_MILESTONES[boss] and type(evidence) == "string", "Invalid advisor boss: " .. boss)
    local id = boss .. "_record"
    local spec = {
        boss = boss, boss_name = name, title = name .. "战后收录", tab = name .. "收录",
        guide = boss, evidence = evidence,
    }
    R.GOALS[id], R.BOSSES[boss], TERMS[id] = spec, spec, aliases
    R.ORDER[#R.ORDER + 1] = id
end

BossGoal("dragonfly", "龙蝇", {"龙蝇", "鳞片", "dragonfly", "dragon scales"})
BossGoal("deerclops", "巨鹿", {"巨鹿", "眼球", "deerclops", "eyeball"})

local SEARCH_ORDER = {}
for _, id in ipairs(Journey.ORDER) do
    R.GOALS[id], TERMS[id] = Journey.GOALS[id], Journey.GOALS[id].aliases
    SEARCH_ORDER[#SEARCH_ORDER + 1] = id
end
for _, id in ipairs(R.ORDER) do SEARCH_ORDER[#SEARCH_ORDER + 1] = id end
for _, id in ipairs({"upgrade", "ruins", "caves", "first_night"}) do SEARCH_ORDER[#SEARCH_ORDER + 1] = id end
for _, id in ipairs({"upgrade", "first_night", "caves", "ruins"}) do R.ORDER[#R.ORDER + 1] = id end

local function Mentions(question, terms)
    for _, term in ipairs(terms) do
        if question:find(term, 1, true) then return true end
    end
    return false
end

local ROUTE_DESTINATIONS = {
    journey_lunar = {"月岛", "隐士岛"},
    journey_shadow = {"暗影中庭"},
}

function R.WantsRouteComparison(question)
    question = question:lower()
    local lunar = Mentions(question, TERMS.journey_lunar)
    local shadow = Mentions(question, TERMS.journey_shadow)
    if Mentions(question, {"分别", "各自", "各查"}) and not Mentions(question, {"比较", "对比", "相比", "还是", "哪个先"}) then
        return false
    end
    if lunar and shadow and Mentions(question, {"还是", "比较", "对比", "相比", "比起", "哪个先", "先哪个",
        "哪边", "哪条", "优先", "取舍", "先后"}) then return true end
    if Mentions(question, {"两条主线", "双主线", "双线", "两线"}) then return true end
    if Mentions(question, {"还是", "和", "跟", "与", "相比", "比起"})
        and Mentions(question, {"月亮", "月线"}) and Mentions(question, {"暗影", "影线"}) then return true end
    -- An explicitly named target anchors questions such as “月亮主线走哪条路线”.
    if lunar or shadow then return false end
    if Mentions(question, {"哪条主线", "哪一条主线"}) then return true end
    if Mentions(question, {"哪条线", "哪一条线"}) and not Mentions(question, {"哪条线去", "哪条线到"}) then
        return true
    end
    if R.Recognize(question) then return false end
    if Mentions(question, {"两条路线", "两条线"}) and not Mentions(question, {"两条线索"}) then return true end
    return Mentions(question, {"先推", "优先", "推进", "先做"})
        and Mentions(question, {"哪条路线", "哪一条路线"})
end

function R.Recognize(question, previous)
    question = question:lower()
    for _, id in ipairs(SEARCH_ORDER) do
        for _, term in ipairs(TERMS[id]) do
            if question:find(term, 1, true) then return id end
        end
    end
    for _, id in ipairs(Journey.ORDER) do
        if Mentions(question, ROUTE_DESTINATIONS[id]) then return id end
    end
    for _, term in ipairs({"继续", "那", "还缺", "下一步", "哪条路", "怎么走", "continue", "where"}) do
        if question:find(term, 1, true) then return previous end
    end
end

function R.Material(part, camp, declared)
    part.camp = camp
    part.declared = declared
    part.verified = (part.carried or 0) + (part.held or 0) + (camp or 0)
    part.planned = math.max(part.verified, declared or 0)
    part.can_declare = part.planned < part.required and (part.usable or 0) < part.required
end

local function BossRecord(state)
    local part = state.facts.ingredients[1]
    if state.complete then return "complete" end
    if state.recording == "recording" then return "recording" end
    if not state.participated then return "challenge_boss" end
    if part.carried > 0 then return state.recording or "submit_evidence" end
    if (part.camp or 0) > 0 then return "retrieve_camp", part.id end
    if (part.declared or 0) > 0 then return "retrieve_declared" end
    return part.camp == nil and "check_camp" or "find_evidence"
end

function R.Plan(id, state)
    if R.GOALS[id] and R.GOALS[id].boss then return BossRecord(state) end
    if id == "upgrade" then
        local plan = Crafting.Plan(state.facts, state.crafting, state.complete)
        return plan.step, plan.item, plan
    end
    return R.Step(id, state)
end

function R.Step(id, state)
    if state.complete then return "complete" end
    if id == "first_night" then
        if not state.has_light and not state.near_light then return "light" end
        return state.phase == "night" and "wait_for_dawn" or "ready_for_night"
    elseif id == "caves" then
        if not state.has_light then return "light" end
        if not state.has_food then return "supplies" end
        return state.has_landmark and "enter_cave" or "find_cave"
    elseif id == "ruins" then
        if not state.in_caves then return "enter_cave" end
        if not state.has_light then return "light" end
        if not state.has_food then return "supplies" end
        return state.has_landmark and "reach_ruins" or "find_ruins"
    end
end

function R.Survival(state)
    if state.ghost then return end
    if not state.in_caves and not state.near_light and not state.first_night_done
        and (state.phase == "night" or (state.phase == "dusk" and not state.has_light)) then
        return "darkness"
    end
    if state.low_hunger and not state.combat then return "hunger" end
end

function R.CompareRouteFacts(rows, focused)
    local rank, primary, secondary = -1
    for _, row in ipairs(rows) do
        local name = row.goal == "journey_lunar" and "月亮线" or "暗影线"
        local priority, text = -1, name .. "已结算。"
        local action, next_step, blocker, unknown
        if row.state == "remote" then
            local location = row.goal == "journey_lunar" and "地表" or "洞穴"
            priority, text = 0, name .. "需到" .. location .. "核实。"
            unknown = text
            if row.preparation then
                priority, action = 2, "先" .. row.title .. "。" .. text
                text = "可" .. row.title .. "，进度仍需到" .. location .. "核实。"
                next_step = row.action or ("先" .. row.title .. "。")
            end
        elseif row.state ~= "complete" then
            local missing
            local parts = row.materials or {}
            for _, part in ipairs(parts) do
                if part.carried < part.required then missing = part; break end
            end
            if missing then
                local deficit = missing.required - missing.carried
                text = name .. "随身缺" .. missing.name .. " ×" .. deficit
                blocker = text .. "。"
                if missing.equipped > 0 then
                    priority = 2
                    next_step = "先从装备栏卸下" .. missing.name .. " ×" .. math.min(deficit, missing.equipped) .. "。"
                    action = text .. "，先卸下" .. missing.name .. " ×" .. math.min(deficit, missing.equipped) .. "。"
                else
                    priority, action = 1, text .. "，先从这里补齐。"
                    next_step = "先补齐" .. missing.name .. " ×" .. deficit .. "。"
                end
                text = text .. "。"
            elseif #parts > 0 then
                priority, text = 3, name .. "：" .. row.title .. "（随身材料齐）。"
                action = "先推进" .. text
                next_step = row.action
            elseif row.action then
                priority, text = 1, name .. "当前是「" .. row.title .. "」。"
                next_step = row.action
                action = "先推进" .. name .. "。" .. next_step
            else
                local stage = "「" .. row.title .. "」，这一步没有已核实的材料清单。"
                priority, text, action = 1, name .. "当前是" .. stage, name .. "可先查看" .. stage
                unknown = "这一步缺少已核实的行动信息。"
            end
        end
        local facts = {summary = text, display = action or text, blocker = blocker, unknown = unknown,
            action = next_step and (name .. "，" .. next_step) or nil}
        if not primary or priority > rank or (priority == rank and row.goal == focused) then
            rank, primary, secondary = priority, facts, primary
        else
            secondary = facts
        end
    end
    return primary, secondary, rank == -1
end

function R.CompareRoutes(rows, focused)
    local primary, secondary, complete = R.CompareRouteFacts(rows, focused)
    return complete and "两条主线均已结算。" or primary.display .. (secondary and secondary.summary or "")
end

return R
