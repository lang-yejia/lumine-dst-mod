local Camp = require("paimon/advisor_camp")
local Facts = require("paimon/advisor_facts")
local Crafting = require("paimon/advisor_crafting")
local Summon = require("paimon/boss_summon")
local Journey = require("paimon/advisor_journey")
local Index = require("journey/expedition_index")
local BossWorld = require("paimon/boss_world")
local Intent = require("paimon/advisor_intent")
local Rules = require("paimon/advisor_rules")

local Q = {TARGETS = {}, BUNDLE = "question_bundle", LIMIT = 3}
local ROUTE_BY_KIND = {}
local function Target(id, kind, aliases, guide_kind, guide, text, fields)
    local entry = fields or {}
    entry.kind, entry.aliases, entry.guide_kind, entry.guide, entry.text = kind, aliases, guide_kind, guide, text
    Q.TARGETS[id] = entry
end

for id, guide in pairs(Summon.GUIDES) do
    Target(id, "summon", guide.aliases, guide.kind, guide.guide, guide.conditions,
        {requirements = guide.items, journey_route = guide.kind})
end
for _, entry in ipairs(Index.Entries()) do
    if entry.kind == "boss" and not Summon.GUIDES[entry.id] then
        local boss = entry.boss
        Target("boss_" .. entry.id, "guide", entry.names, "boss", entry.id, boss.trigger, {
            name = boss.title, localized_name = entry.localized_name, where = boss.where, prepare = boss.prep,
            mutation_tuning = boss.mutation_tuning, journey_route = boss.route,
            base_target = boss.mutation_tuning and boss.related and boss.related[1] and ("boss_" .. boss.related[1]),
            journey_step = boss.route and Index.BossStep(boss.route, entry.id) ~= nil,
            fight = boss.fight,
        })
    end
end
Target("item_fossil_piece", "item", {"化石碎片", "化石片", "化石", "fossil piece", "fossil_piece"}, "shadow", "weaver",
    "在洞穴暗影中庭的远古大门旁，用八块化石碎片拼成正确的骨架。",
    {item = "fossil_piece", name = "化石碎片", amount = 8, route = "journey_shadow", stage = "weaver"})
Target("item_atrium_key", "item", {"远古钥匙", "ancient key", "atrium key", "atrium_key"}, "shadow", "weaver",
    "召唤织影者要使用已插入远古钥匙、正等待织影者的大门。",
    {item = "atrium_key", name = "远古钥匙", amount = 1, route = "journey_shadow", stage = "weaver"})
Target("item_alterguardianhatshard", "item", {"启迪碎片", "enlightened shard", "alterguardianhatshard"}, "lunar", "rift",
    "开启月亮裂隙用一枚启迪碎片。带去地表找瓦格斯塔夫的实验设备。",
    {item = "alterguardianhatshard", name = "启迪碎片", amount = 1, route = "journey_lunar", stage = "rift"})
Target("item_vault_key", "item", {"圣所钥石", "钥石", "vault key", "vault_key"}, "shadow", "ritual",
    "把圣所钥石带到修复后的远古大门，交给第二只召唤之手。",
    {item = "vault_key", name = "圣所钥石", amount = 1, route = "journey_shadow", stage = "ritual", handoff = true})
Target("item_dreadstone", "item", {"绝望石", "dreadstone"}, "shadow", "repair",
    "击败远古织影者后，向远古大门旁的第一只召唤之手提交五块绝望石。",
    {item = "dreadstone", name = "绝望石", amount = 5, route = "journey_shadow", stage = "repair"})
Target("recipe_upgrade", "recipe", {"精制旅人折叠工具", "精制折叠工具", "折叠工具", "lumine_travel_multitool_refined"},
    nil, nil, "精制旅人折叠工具的制作条件以本机配方为准。",
    {route = "upgrade"})
for _, route in ipairs(Journey.ORDER) do
    local spec = Journey.GOALS[route]
    ROUTE_BY_KIND[spec.route] = route
    Target("query_" .. route, "route", {spec.aliases[1], spec.aliases[2], spec.aliases[3]}, spec.route, "overview",
        Index.Entry(spec.route, "overview").body, {route = route})
end

local function Has(question, terms)
    for _, term in ipairs(terms) do
        if question:find(term, 1, true) then return true end
    end
    return false
end

local function GuideMatch(question, alias, from)
    if not alias or alias == "" then return end
    local start, stop = question:find(alias, from, true)
    while start do
        local boundary = (start == 1 or not alias:find("^%w") or not question:sub(start - 1, start - 1):find("[%w_]"))
            and (not alias:find("%w$") or not question:sub(stop + 1, stop + 1):find("[%w_]"))
        if boundary then return start, stop end
        start, stop = question:find(alias, start + 1, true)
    end
end

local function MatchBoss(question)
    local matches = {}
    for id, spec in pairs(Q.TARGETS) do
        if spec.kind == "guide" or spec.kind == "summon" then
            local function Find(alias)
                local start, stop = GuideMatch(question, alias, 1)
                while start do
                    matches[#matches + 1] = {id = id, start = start, stop = stop}
                    start, stop = GuideMatch(question, alias, start + 1)
                end
            end
            for _, alias in ipairs(spec.aliases) do Find(alias) end
            Find(spec.localized_name)
        end
    end
    local candidates, seen = {}, {}
    for _, match in ipairs(matches) do
        local nested = false
        for _, other in ipairs(matches) do
            if other.start <= match.start and other.stop >= match.stop
                and other.stop - other.start > match.stop - match.start then
                nested = true
                break
            end
        end
        if not nested then
            if not seen[match.id] then
                seen[match.id] = true
                candidates[#candidates + 1] = {id = match.id, start = match.start}
            end
        end
    end
    return #candidates == 1 and candidates[1].id or nil, #candidates > 1, candidates
end

local function RouteQuery(goal, route, intent)
    return {goal = goal, route = route, intent = intent, action = intent}
end

function Q.ToolGoal(query)
    return query.route or query.goal
end

local function BindOtherTargets(question, route_names)
    local matches, lengths, count, mentions = {}, {}, 0, {}
    for id, spec in pairs(Q.TARGETS) do
        if spec.kind == "item" or spec.kind == "recipe" or spec.kind == "route" and route_names then
            local size, first = 0
            for _, alias in ipairs(spec.aliases) do
                local at = GuideMatch(question, alias, 1)
                if at then
                    size = math.max(size, #alias)
                    if not first or at < first then first = at end
                end
            end
            if size > 0 then
                local kind = spec.kind
                mentions[#mentions + 1] = {id = id, start = first}
                if kind == "item" then count = count + 1 end
                if not lengths[kind] or size > lengths[kind] or size == lengths[kind] and id < matches[kind] then
                    matches[kind], lengths[kind] = id, size
                end
            end
        end
    end
    return matches, count, mentions
end

local function ResolveOne(question, previous, context, intent, related, forced)
    local compare = false
    local direct_route = not compare and not Has(question, {"哪条路", "怎么走", "怎么去"})
    local matches, named_items = BindOtherTargets(question, direct_route)
    local recording = not intent.guide and not intent.world and Has(question, {"收录", "登记", "记录"})
    local boss, ambiguous
    if not recording then boss, ambiguous = MatchBoss(question) end
    if ambiguous then
        for _, verb in ipairs({"变成", "变为", "变异成", "转化成"}) do
            local _, last = question:find(verb, 1, true)
            if last then
                local destination = MatchBoss(question:sub(last + 1))
                if destination then boss, ambiguous = destination, false end
                break
            end
        end
    end
    if boss and Q.TARGETS[boss].journey_route and intent.navigation then boss = nil end
    if not forced and named_items > 1 and (intent.materials or intent.deliver) then
        return nil, "你想先核对哪一件物品？可以分两次问。"
    end
    local explicit_item = matches.item and (intent.materials or intent.deliver)
    if ambiguous and not explicit_item and not forced then
        return nil, "你想先查哪一种首领？请指定完整名字。"
    end

    local selected = forced or explicit_item and matches.item or matches.recipe or boss or matches.item or matches.route
    local inherited
    local ambiguous_stock = previous and Q.TARGETS[previous.goal].kind == "item" and intent.materials
        and not intent.stock_follow and not intent.generic_inventory
    if not selected and previous and not ambiguous_stock and (related or intent.follow or intent.world and intent.guide) then
        selected, inherited = previous.goal, previous
    end
    if selected then
        local spec = Q.TARGETS[selected]
        if spec.kind == "guide" or spec.kind == "summon" then
            local route = ROUTE_BY_KIND[spec.journey_route]
            local access = spec.journey_step and not spec.mutation_tuning and intent.world and intent.ready and not intent.prep
            if route and not compare and not intent.fight and not intent.hypothetical
                and (intent.progress or access or (intent.materials and (intent.stock or intent.world) and not intent.prep
                    and (not intent.guide or intent.world) and spec.kind == "guide")
                    or inherited and inherited.route and not intent.guide and not intent.world and not intent.ready) then
                local read_materials = intent.materials or not intent.progress and inherited and inherited.route
                    and inherited.intent == "materials"
                return RouteQuery(selected, route, read_materials and "materials" or "progress")
            end
            local world = intent.world or spec.kind == "summon" and intent.ready and not intent.hypothetical
                or inherited and inherited.intent == "world" and not intent.guide and not intent.hypothetical and not intent.prep
            return {goal = selected, intent = world and "world" or "guide",
                action = intent.fight and "fight" or intent.where and "where" or intent.prep and "prep" or "guide",
                forecast = world and intent.forecast or nil}
        elseif spec.kind == "item" then
            local read = intent.materials and intent.stock_context or intent.world
                or inherited and inherited.intent == "materials" and not intent.hypothetical
            return {goal = selected, intent = intent.deliver and "handoff" or read and "materials" or "guide",
                action = intent.camp and "camp" or "count"}
        elseif spec.kind == "route" then
            if intent.hypothetical or intent.guide and not intent.progress and not intent.materials and not intent.world then
                return {goal = selected, intent = "guide", action = "guide"}
            end
            if intent.materials or inherited and inherited.route then
                return RouteQuery(selected, spec.route,
                    intent.materials and "materials" or intent.progress and "progress" or inherited.intent)
            end
            return {goal = selected, intent = "progress", action = "progress"}
        end
        return {goal = selected, intent = "recipe", action = "recipe"}
    end
    if not compare and not intent.guide and Journey.GOALS[context] then
        if intent.materials and intent.generic_inventory then
            return RouteQuery("query_" .. context, context, "materials")
        end
        if intent.progress and not intent.materials then
            return RouteQuery("query_" .. context, context, "progress")
        end
    end
    if not compare and intent.guide and Has(question, {"首领", "boss", "它", "牠"}) then
        return nil, "你指的是哪种首领？请说一下首领的名字。"
    end
    if not compare and intent.deliver then
        return nil, "你要交哪件物品？例如「圣所钥石交给谁」。"
    end
    if not compare and Has(question, {"召唤", "summon"}) then
        return nil, "暂未识别要查的首领。可以试试「远古织影者」或「蜂后」。"
    end
    if not compare and intent.materials and not intent.generic_inventory
        and not Has(question, {"库存怎么样", "库存够不够"}) then
        return nil, "要核对哪件物品？例如「营地有多少启迪碎片」。"
    end
end

local function AddNote(notes, note)
    for _, existing in ipairs(notes) do if existing == note then return end end
    notes[#notes + 1] = note
end

local function ApplyExclusions(part, exclusions)
    local denied = part.exclude or {}
    for _, exclusion in ipairs(exclusions) do
        local spec = exclusion.goal and Q.TARGETS[exclusion.goal]
        local compared_route = part.intent == "compare" and spec and (spec.kind == "route" or spec.journey_route)
        if not exclusion.goal or exclusion.goal == part.goal or compared_route then
            for key, value in pairs(exclusion.fields) do if value then denied[key] = true end end
        end
    end
    local action, intent = part.action, part.intent
    if intent == "compare" and (denied.progress or denied.save or denied.carried or denied.materials) then
        return nil, "比较当前两条路线需要两条线的进度和随身材料。可以改问其中一条线的阶段。"
    end
    if intent == "compare" and denied.compare or intent == "progress" and (denied.progress or denied.save)
        or intent == "world" and (denied.world or denied.save)
        or intent == "materials" and (denied.materials or denied.save or denied.camp and denied.carried)
        or intent == "recipe" and denied.save
        or intent == "guide" and (denied.guide or denied[action] or action == "guide" and denied.mechanism) then
        return
    end
    if next(denied) then part.exclude = denied end
    if part.route and intent == "materials" and denied.carried then
        return nil, "只查营地时，请指定要核对的物品。"
    end
    if intent == "materials" and denied.camp and action == "camp" then return end
    return part
end

local function AddPart(parts, part)
    for index, existing in ipairs(parts) do
        if existing.goal == part.goal and existing.intent == part.intent and existing.action == part.action then
            existing.forecast = existing.forecast or part.forecast
            return
        end
        if existing.goal == part.goal then
            local spec = Q.TARGETS[part.goal]
            if spec and spec.kind == "item" and (existing.intent == "materials" and part.intent == "guide"
                or existing.intent == "guide" and part.intent == "materials"
                or existing.intent == "materials" and part.intent == "materials") then
                if existing.intent == "guide" or part.intent == "materials" and part.action ~= "camp" then parts[index] = part end
                return
            end
            if spec and spec.kind == "guide" and existing.intent == "guide" and part.intent == "guide"
                and ((existing.action == "where" and part.action == "guide") or (existing.action == "guide" and part.action == "where"))
                and not (existing.exclude and existing.exclude.mechanism or part.exclude and part.exclude.mechanism) then
                if part.action == "where" then parts[index] = part end
                return
            end
        end
        if existing.route and existing.route == part.route then
            if existing.intent ~= "materials" then parts[index] = part end
            return
        end
        if existing.goal == part.goal and (part.action == "guide" or existing.action == "guide" or part.action == existing.action)
            and (part.intent == "world" and existing.intent == "guide"
            or part.intent == "guide" and existing.intent == "world") then
            local world = part.intent == "world" and part or existing
            local guide = part.intent == "guide" and part or existing
            if guide.action ~= "guide" then world.action = guide.action end
            world.forecast = world.forecast or guide.forecast
            parts[index] = world
            return
        end
    end
    parts[#parts + 1] = part
end

local function Mentions(text)
    local _, _, bosses = MatchBoss(text)
    local _, _, others = BindOtherTargets(text, true)
    for _, boss in ipairs(bosses) do others[#others + 1] = boss end
    table.sort(others, function(a, b)
        if a.start ~= b.start then return a.start < b.start end
        return a.id < b.id
    end)
    return others
end

local function HasRoutes(mentions)
    local routes = {}
    for _, target in ipairs(mentions) do
        local spec = Q.TARGETS[target.id]
        local route = spec.kind == "route" and spec.route or ROUTE_BY_KIND[spec.journey_route]
        if route then routes[route] = true end
    end
    return routes.journey_shadow and routes.journey_lunar
end

local function SharedTargets(group, text, mentions)
    local flags = Intent.Read(text)
    local metric = Intent.StockComparison(text, flags)
    if not Intent.Separate(text) and not metric then return end
    local actions = 0
    for _, clause in ipairs(group.clauses) do
        if clause.flags and clause.flags.asks and not clause.extra then actions = actions + 1 end
    end
    if actions > 1 then return end
    local list = {}
    local kind = flags.materials and not flags.deliver and "item" or not flags.materials and "route" or nil
    if not kind then return end
    for _, target in ipairs(mentions) do
        if Q.TARGETS[target.id].kind == kind then list[#list + 1] = target.id end
    end
    if #list > 1 then return list, flags, metric end
end

function Q.Resolve(question, previous, context)
    question = question:match("^%s*(.-)%s*$"):lower()
    local groups, exclusions, parts, notes = Intent.Groups(question), {}, {}, {}
    local unique, ambiguous, has_forecast, has_travel = nil, false, false, false
    for _, group in ipairs(groups) do
        local comparison = {}
        for _, clause in ipairs(group.clauses) do
            local flags = Intent.Read(clause.text)
            local bound = ResolveOne(clause.text, nil, nil, flags)
            local exclusion = Intent.Excludes(clause.text)
            if exclusion then
                exclusions[#exclusions + 1] = {fields = exclusion, goal = bound and bound.goal}
                clause.skip = true
            else
                clause.flags, clause.bound = flags, bound
                group.travel = group.travel or flags.travel
                has_travel = has_travel or flags.travel
                has_forecast = has_forecast or flags.forecast
                if bound then
                    if unique and unique.goal ~= bound.goal then ambiguous = true end
                    unique = bound
                end
                if Intent.OnlyGuide(clause.text, flags) then
                    exclusions[#exclusions + 1] = {fields = {save = true}, goal = bound and bound.goal}
                end
                if Has(clause.text:sub(1, 12), {"顺便", "另外", "同时", "也帮我", "再帮我", "并查", "然后查"}) then
                    clause.extra = true
                else
                    comparison[#comparison + 1] = clause.text
                end
            end
        end
        local text = table.concat(comparison, "，")
        local mentions = (Intent.Relation(text) or Intent.Separate(text) or Intent.StockComparison(text, Intent.Read(text)))
            and Mentions(text)
        group.compare = Rules.WantsRouteComparison(text) or mentions and Intent.Relation(text) and HasRoutes(mentions)
        if mentions and not group.compare then
            group.shared, group.shared_intent, group.stock_metric = SharedTargets(group, text, mentions)
            group.request = text
        end
    end

    if previous and previous.parts then
        local first = previous.parts[1]
        for _, part in ipairs(previous.parts) do
            if part.goal ~= first.goal then first = nil; break end
        end
        previous = first
    end
    if previous and not Q.TARGETS[previous.goal] then previous = nil end
    local nearby
    local stock_comparisons = {}
    for _, group in ipairs(groups) do
        if group.compare then
            local comparison, reason = ApplyExclusions({goal = "routes", intent = "compare", action = "compare",
                focused = context}, exclusions)
            if comparison then AddPart(parts, comparison) end
            if reason then AddNote(notes, reason) end
        end
        if group.shared then
            if group.stock_metric then
                stock_comparisons[#stock_comparisons + 1] = {metric = group.stock_metric.metric,
                    lowest = group.stock_metric.lowest, goals = group.shared}
            end
            for _, id in ipairs(group.shared) do
                local part = ResolveOne(group.request, nil, context, group.shared_intent, false, id)
                local allowed, reason = ApplyExclusions(part, exclusions)
                if allowed then AddPart(parts, allowed) end
                if reason then AddNote(notes, reason) end
            end
        end
        local adjacent
        for _, clause in ipairs(group.clauses) do
            if not clause.skip and (not (group.compare or group.shared) or clause.extra) then
                local flags = Intent.Read(clause.text, group.travel or not ambiguous and unique and has_travel)
                local bound = clause.bound
                if not flags.preamble and (flags.asks or bound) then
                    local referent = adjacent or not ambiguous and (nearby or unique)
                    local related = not bound and referent ~= nil and (flags.asks or flags.verify)
                    local part, clarify = ResolveOne(clause.text, referent or previous, context, flags, related)
                    if part then
                        if bound then adjacent, nearby = part, part end
                        if part.intent == "world" and has_forecast and not ambiguous then part.forecast = true end
                        if Intent.OnlyRead(clause.text) and part.intent ~= "guide" then
                            part.exclude = {guide = true}
                            if part.intent == "materials" then
                                if flags.camp then part.exclude.carried = true
                                elseif flags.stock then part.exclude.camp = true end
                            end
                        end
                        local allowed, reason = ApplyExclusions(part, exclusions)
                        if allowed then AddPart(parts, allowed) end
                        if reason then AddNote(notes, reason) end
                    elseif clarify then
                        AddNote(notes, clarify)
                    elseif flags.verify and not referent then
                        AddNote(notes, "你想核实哪个首领、物品或路线的现场状态？")
                    end
                end
            end
        end
    end
    if #parts == 0 then
        if #notes > 0 then return nil, table.concat(notes, " ") end
        if #exclusions > 0 then return nil, "这条请求已排除相关查询。你希望查看哪一项？" end
        return
    end
    if #parts == 1 and parts[1].intent == "compare" and #notes == 0 then return nil, nil, true end
    if #parts == 1 and parts[1].intent ~= "compare" and #stock_comparisons == 0 then
        if Q.TARGETS[parts[1].goal].kind == "route" and #exclusions == 0
            and Has(question, {"哪条路", "怎么走", "怎么去"}) and not Intent.Read(question).progress then return end
        parts[1].note = #notes > 0 and table.concat(notes, " ") or nil
        return parts[1]
    end
    if #parts > Q.LIMIT then
        for i = #parts, Q.LIMIT + 1, -1 do parts[i] = nil end
        AddNote(notes, "这次先核对前三项。剩下的请另问一条。")
    end
    return {goal = Q.BUNDLE, intent = "compound", parts = parts, notes = notes, stock_comparisons = stock_comparisons}
end

function Q.Source(spec, progress)
    if spec.kind == "route" and progress and progress.guide_source then
        local kind, id = progress.guide_source:match("^([^/]+)/(.+)$")
        if kind == spec.guide_kind then return kind, id end
    end
    return spec.guide_kind, spec.guide
end

function Q.ReadItem(advisor, spec, query)
    local exclude = query.exclude or {}
    local site
    if spec.stage == "weaver" and not exclude.world and query.action ~= "camp" then
        site = Summon.Read("stalker_atrium", advisor.inst)
    end
    local cave = TheWorld:HasTag("cave")
    local remote = (spec.route == "journey_lunar") == cave
    local data = {scope = remote and "remote" or "local"}
    if site and spec.item == "atrium_key" then data.installed = site.key end
    if site and spec.item == "fossil_piece" then data.placed = site.placed end
    if not exclude.carried and advisor.inst.components.inventory then
        data.carried = Facts.Evidence(advisor.inst, spec.item).ingredients[1].carried
    end
    if not exclude.camp then
        local marker = advisor:CampMarker()
        if marker then
            local stock = Camp.Read(advisor.inst, marker, {[spec.item] = true})
            data.camp = stock[spec.item] or 0
        else
            local history = Camp.History(advisor, spec.route .. ":" .. spec.stage)
            if history and history.counts[spec.item] ~= nil then
                data.last_seen, data.last_day = history.counts[spec.item], history.day
            end
        end
    end
    if not (exclude.camp and exclude.world) then
        local declarations = advisor.declared[spec.route] or (advisor.preview_goal == spec.route and advisor.preview_declared)
        data.declared = declarations and declarations[spec.item] or nil
    end
    return data
end

local function ItemStatus(spec, evidence, query)
    local action, exclude = query.action, query.exclude or {}
    if exclude.camp and exclude.world and not exclude.carried then
        return spec.name .. (evidence.carried and ("随身 ×" .. evidence.carried) or "随身待核实") .. "。"
    end
    if evidence.installed == "inserted" then return "远古钥匙已插入大门，无需再找一把。" end
    local pieces = {}
    if not exclude.carried then
        pieces[#pieces + 1] = spec.name .. (evidence.carried and ("随身 ×" .. evidence.carried) or "随身待核实")
    else
        pieces[#pieces + 1] = spec.name
    end
    if not exclude.camp then
        if evidence.camp then
            pieces[#pieces + 1] = "营地 ×" .. evidence.camp
        elseif evidence.last_seen then
            pieces[#pieces + 1] = "营地待核实（第" .. evidence.last_day .. "日历史 ×" .. evidence.last_seen .. "）"
        else
            pieces[#pieces + 1] = "营地待核实"
        end
    end
    if evidence.declared then pieces[#pieces + 1] = "自报 ×" .. evidence.declared end
    if evidence.installed == "unknown" then
        pieces[#pieces + 1] = "大门钥匙待核实"
    elseif action ~= "camp" and evidence.carried then
        local missing = math.max(0, spec.amount - (evidence.placed or 0) - evidence.carried)
        local prefix = spec.item == "fossil_piece" and not evidence.placed and "按新骨架计，" or ""
        pieces[#pieces + 1] = prefix .. (missing > 0 and "随身还差 " .. missing .. " 件" or "随身数量已达所需")
        if missing > 0 and (evidence.camp or 0) > 0 then
            pieces[#pieces + 1] = "可从营地取回 ×" .. math.min(missing, evidence.camp)
        end
    end
    if evidence.scope == "remote" then
        pieces[#pieces + 1] = "现场进度需到" .. (spec.route == "journey_lunar" and "地表" or "洞穴") .. "核实"
    end
    return #pieces > 0 and table.concat(pieces, "；") .. "。" or nil
end

function Q.ValidFocus(focus, evidence)
    return focus == nil or evidence.boss_world ~= nil and (focus == "mechanism" or focus == "world" or focus == "next_step")
end

local function RouteImmediate(evidence)
    for _, row in ipairs(evidence.materials or {}) do
        local need = row.need
        if need and need.missing > 0 then
            if need.unequip > 0 then return "先从装备栏卸回" .. row.name .. " ×" .. need.unequip .. "。" end
            if need.fetch > 0 then return "先从营地取回" .. row.name .. " ×" .. need.fetch .. "。" end
            return "先补齐" .. row.name .. " ×" .. need.missing .. "。"
        end
    end
end

local function RouteAnswer(query, evidence)
    local progress = evidence.progress
    local step = progress.detail or ("先处理「" .. progress.title .. "」。")
    if progress.route_state == "remote" then
        local previous = progress.previous_day and progress.previous_title
            and ("第 " .. progress.previous_day .. " 天核实过「" .. progress.previous_title .. "」，到对应分片后复查该阶段。")
        return {text = step, detail = previous or "这条线的现场进度需要到对应分片核实。"}
    end
    if query.intent ~= "materials" or progress.confirmed then
        return {text = not progress.confirmed and RouteImmediate(evidence) or step}
    end
    local materials, notes = evidence.materials or {}, {}
    for _, row in ipairs(materials) do
        local need = row.need or Crafting.MaterialNeed({required = row.required, carried = row.carried, held = row.equipped,
            camp = row.camp, declared = row.declared}, false)
        if need.missing > 0 then
            local note = row.name .. "还差 ×" .. need.missing
            if need.unequip > 0 then note = note .. "，先从装备栏卸回 ×" .. need.unequip end
            if need.fetch > 0 then
                note = note .. "，可从营地取回 ×" .. need.fetch
            elseif row.last_seen and row.last_day then
                note = note .. "，第 " .. row.last_day .. " 天营地历史 ×" .. row.last_seen .. "，取用前先核实"
            elseif row.camp == nil and not (query.exclude and query.exclude.camp) then
                note = note .. "，营地待核实"
            end
            notes[#notes + 1] = note .. "。"
        end
    end
    local text = #materials == 0 and "当前步骤缺少可核实的材料清单。"
        or #notes == 0 and "随身材料已达到当前步骤的清单要求。" or table.concat(notes, " ")
    return {text = text, detail = step, guide = true}
end

local function RecipeFacts(recipe)
    local readiness = recipe.readiness
    local name = "「" .. readiness.name .. "」"
    local station = readiness.station
    local state = readiness.state
    local assessment = ({
        ready = "当前可以制作" .. name .. "。",
        blocked = "当前不能直接制作" .. name .. "。",
        technology = "配方科技条件当前不满足，不能直接制作" .. name .. "。",
        ineligible = "当前角色不能学" .. name .. "的配方。",
        owned = "身上已有" .. name .. "成品。",
        complete = "制作目标已完成。",
        unknown = name .. "的配方或制作条件待核实。",
    })[state]
    local action, blocked = nil, {}
    local technology = station and ("先到" .. station .. "旁解锁或原型制作。") or "先满足这张配方的科技条件。"
    if state == "ready" then
        action = (station and "可在" .. station .. "旁打开制作栏。" or "可打开制作栏制作。")
    elseif state == "technology" then action = technology
    elseif state == "blocked" then
        for _, row in ipairs(readiness.shortages or {}) do
            blocked[#blocked + 1] = "缺" .. row.name .. " ×" .. row.amount .. "。"
        end
        local pick = (readiness.shortages or {})[1]
        if pick then
            local step = recipe.recipe_action or {}
            if pick.unequip > 0 then action = "先从装备栏卸回" .. pick.name .. " ×" .. pick.unequip .. "。"
            elseif pick.fetch > 0 then action = "先从营地取回" .. pick.name .. " ×" .. pick.fetch .. "。"
            elseif recipe.step == "ready" and step.name and step.name ~= readiness.name then
                action = "先制作缺少的中间件「" .. step.name .. "」。"
            else action = "先补齐" .. pick.name .. " ×" .. pick.amount .. "。" end
        end
    end
    local unknown = state == "blocked" and #blocked == 0 and "制作栏判定材料不足，缺哪项需在制作栏核实。" or nil
    local tech_blocker = state == "blocked" and readiness.technology == "missing" and
        (station and "当前还未满足" .. station .. "提供的科技条件。" or "配方的科技条件也尚未满足。") or nil
    return {assessment = assessment, kind = state == "unknown" and "unknown" or "live",
        blockers = blocked, action = action, unknown = unknown, tech_blocker = tech_blocker}
end

local function AnswerOne(query, evidence, focus)
    if query.intent == "tracking" then
        local goal = Rules.GOALS[evidence.tracked]
        if not goal then return {text = "存档里没有已设定的追踪目标。"} end
        return {text = "存档里的追踪目标是「" .. goal.tab .. "」"
            .. (evidence.paused and "，当前已暂停。" or "，正在追踪。")}
    end
    if query.intent == "compare" then
        local primary, secondary, complete = Rules.CompareRouteFacts(evidence.routes, query.focused)
        if complete then return {text = "两条主线均已结算。", guide = true} end
        return {text = primary.action or primary.display,
            detail = (primary.action and primary.summary or "") .. (secondary and secondary.summary or ""), guide = true}
    end
    if query.route then return RouteAnswer(query, evidence) end
    local spec = Q.TARGETS[query.goal]
    local exclude = query.exclude or {}
    local text, status = spec.text, nil
    if spec.kind == "summon" and evidence.site then
        status = Summon.Status(evidence.site, evidence.materials or {})
        if exclude.mechanism or exclude.guide then text, status = status, nil end
    elseif spec.kind == "guide" then
        text = spec.name .. "。" .. spec.text
        if query.action == "where" then
            text = spec.name .. "。出现位置：" .. spec.where .. (exclude.mechanism and "" or spec.text)
        end
        if query.action == "fight" then text = spec.name .. "。" .. spec.fight end
        status = not exclude.prep and spec.prepare or nil
        if query.action == "prep" then
            text, status = spec.name .. "。" .. spec.prepare, not exclude.mechanism and spec.text or nil
        end
        if evidence.boss_world then
            local live, next_step = BossWorld.Status(evidence.boss_world)
            local prep = status and " " .. status or ""
            if query.forecast then next_step = next_step .. "出发前再核实，当时的裂隙状态可能变化。" end
            local hide_guide = exclude.guide or exclude.mechanism and query.action == "guide"
            if focus == "mechanism" and not hide_guide then
                text, status = text .. "\n" .. live, next_step .. prep
            else
                status = not hide_guide and (text .. prep) or nil
                text = focus == "next_step" and next_step .. "\n" .. live or live .. "\n" .. next_step
            end
        elseif query.intent == "world" then
            text = (exclude.guide or exclude.mechanism and query.action == "guide") and "当前出现状态待核实。"
                or text .. "\n当前出现状态待核实。"
        end
    elseif spec.kind == "item" and evidence.item then
        text, status = ItemStatus(spec, evidence.item, query), not exclude.guide and not exclude.mechanism and spec.text or nil
    elseif spec.kind == "recipe" then
        local recipe = evidence.recipe
        if recipe.readiness then
            local facts = RecipeFacts(recipe)
            local detail = table.concat({facts.tech_blocker or "", facts.action or "", facts.unknown or ""})
            return {text = facts.assessment .. table.concat(facts.blockers), detail = detail ~= "" and detail or nil}
        end
        local steps = {ready = "当前可以打开制作栏制作。", technology = "先到对应制作站核实科技。",
            owned = "身上已有成品。", complete = "制作目标已完成。", ineligible = "当前角色不能学这个配方。"}
        local action = recipe.recipe_action or {}
        local name = action.name or "这一步的配方"
        local station = action.station or recipe.station
        text = (station and "制作站：" .. station .. "。" or "") .. name .. "。" ..
            (steps[recipe.step] or "制作条件或所需材料尚待核实。")
        local notes = {}
        for _, row in ipairs(recipe.materials or {}) do
            if row.need and row.need.missing > 0 then
                notes[#notes + 1] = row.name .. "差 ×" .. row.need.missing
            end
        end
        if #notes > 0 then status = table.concat(notes, "；") .. "。" end
    elseif spec.kind == "route" and evidence.progress then
        return RouteAnswer(query, evidence)
    end
    return {text = text, detail = status, guide = spec.kind == "guide" or nil}
end

local function CompareStock(options, snapshots)
    local names, best, other = {}, nil, nil
    local metric = options.metric
    for _, goal in ipairs(options.goals) do
        local item, spec = snapshots[goal], Q.TARGETS[goal]
        local value = item and item[metric]
        if metric == "missing" and item then
            if item.installed == "inserted" then
                value = 0
            elseif item.carried and item.installed ~= "unknown"
                and (spec.item ~= "fossil_piece" or item.placed) then
                value = math.max(0, spec.amount - (item.placed or 0) - item.carried)
            end
        end
        if value == nil then return "有物品的当前数量或需求待核实，先查看各项的已知证据。" end
        if not best or (options.lowest and value < best) or (not options.lowest and value > best) then
            names, best = {}, value
        end
        if value == best then names[#names + 1] = spec.name end
        other = not other and value or (options.lowest and math.max(other, value) or math.min(other, value))
    end
    local label = ({camp = "营地数量", carried = "随身数量", missing = "当前缺口"})[metric]
    if best == other then return label .. "一样，均为 ×" .. best .. "。" end
    return label .. (options.lowest and "最低的是" or "最高的是") .. table.concat(names, "、") .. " ×" .. best .. "。"
end

function Q.Answer(query, evidence, focus)
    if not query.parts then
        local answer = AnswerOne(query, evidence, focus)
        if query.note then answer.detail = answer.detail and (answer.detail .. "\n" .. query.note) or query.note end
        return answer
    end
    local pages, stocks = {}, {}
    for _, observed in ipairs(evidence.parts) do
        if observed.item then stocks[observed.goal] = observed.item end
    end
    for _, comparison in ipairs(query.stock_comparisons) do
        pages[#pages + 1] = {text = CompareStock(comparison, stocks)}
    end
    for index, part in ipairs(query.parts) do
        local observed = evidence.parts[index]
        local answer = AnswerOne(part, observed)
        local reference = observed.reference
        local entry = reference and Index.Entry(reference.jump.kind, reference.jump.id)
        pages[#pages + 1] = {text = answer.text, source = entry and entry.title, part = index}
        if answer.detail then pages[#pages + 1] = {text = answer.detail, source = entry and entry.title, part = index} end
    end
    if #query.notes > 0 then pages[#pages + 1] = {text = table.concat(query.notes, " ")} end
    return {text = pages[1].text, pages = pages, guide = true}
end

function Q.AnswerCards(query, evidence)
    local cards, stocks = {}, {}
    local function Add(part, kind, text, required)
        if text and text ~= "" then
            cards[#cards + 1] = {part = part, kind = kind, text = text, required = required == true}
        end
    end
    for _, observed in ipairs(evidence.parts) do
        if observed.item then stocks[observed.goal] = observed.item end
    end
    for _, comparison in ipairs(query.stock_comparisons) do
        Add(0, "progress", CompareStock(comparison, stocks), true)
    end
    for index, part in ipairs(query.parts) do
        local observed = evidence.parts[index]
        local spec, exclude = Q.TARGETS[part.goal], part.exclude or {}
        local live = observed.boss_world
        local item = observed.item
        local progress = observed.progress
        local answer = AnswerOne(part, observed)
        if part.intent == "tracking" then
            Add(index, "live", answer.text, true)
        elseif spec and spec.kind == "guide" then
            local static = ({where = spec.where, fight = spec.fight, prep = spec.prepare})[part.action] or spec.text
            if not (exclude.guide or exclude.mechanism and part.action == "guide") then
                Add(index, "handbook", spec.name .. "：" .. static, true)
                if part.action == "where" and not exclude.mechanism then Add(index, "handbook", spec.text) end
            end
            if live then
                local status, unlock, action, history = BossWorld.AnswerFacts(live)
                Add(index, live.active == "unknown" and "unknown" or "live", status, true)
                Add(index, live.enabled == "unknown" and "unknown" or "live", unlock)
                if history then
                    Add(index, "history", history, true)
                    Add(index, "action", "先到地表复查月亮裂隙是否活跃。")
                else
                    Add(index, live.mutation == "no" and "blocker" or "action", action, true)
                end
                if part.forecast then Add(index, "unknown", "出发前再核实，当时的裂隙状态可能变化。", true) end
            elseif part.intent == "world" then
                Add(index, "unknown", "当前出现状态待核实。", true)
            end
        elseif item then
            local name = spec.name
            if not exclude.carried then
                Add(index, item.carried and "live" or "unknown",
                    name .. (item.carried and ("随身 ×" .. item.carried .. "。") or "随身数量待核实。"), true)
            end
            if not exclude.camp then
                Add(index, item.camp and "live" or "unknown", name ..
                    (item.camp and ("营地 ×" .. item.camp .. "。") or "营地数量待核实。"), true)
                if item.last_seen then
                    Add(index, "history", "第 " .. item.last_day .. " 天营地历史 ×" .. item.last_seen .. "，取用前先核实。", true)
                end
            end
            if item.declared and not (exclude.guide and exclude.world) then
                Add(index, "reported", name .. "自报 ×" .. item.declared .. "。")
            end
            if item.installed == "inserted" then
                Add(index, "live", "远古钥匙已插入大门，无需再找一把。", true)
            elseif item.installed == "unknown" then
                Add(index, "unknown", "大门钥匙待核实。", true)
            elseif item.carried and not exclude.world then
                local missing = math.max(0, spec.amount - (item.placed or 0) - item.carried)
                local prefix = spec.item == "fossil_piece" and not item.placed and "按新骨架计，" or ""
                local fetch = math.min(missing, item.camp or 0)
                Add(index, "action", prefix .. (missing == 0 and "随身数量已达所需。"
                    or "随身还差 " .. missing .. " 件" .. (fetch > 0 and ("，可从营地取回 ×" .. fetch) or "") .. "。"), true)
            end
            if item.scope == "remote" and not exclude.world then
                Add(index, "unknown", "现场进度需到" .. (spec.route == "journey_lunar" and "地表" or "洞穴") .. "核实。", true)
            end
            if not exclude.guide then Add(index, "handbook", spec.text) end
        elseif observed.site then
            for _, row in ipairs(Summon.AnswerFacts(observed.site, observed.materials or {})) do
                Add(index, row.kind, row.text, true)
            end
            if not (exclude.guide or exclude.mechanism) then Add(index, "handbook", spec.text, true) end
        elseif progress then
            if progress.route_state == "remote" then
                Add(index, "unknown", "这条线的现场进度需要到对应分片核实。", true)
                if progress.previous_day and progress.previous_title then Add(index, "history", answer.detail, true) end
            else
                Add(index, "progress", "这条线当前是「" .. progress.title .. "」。", true)
                if part.intent == "materials" and not progress.confirmed then
                    local known = false
                    for _, row in ipairs(observed.materials or {}) do
                        local need = row.need
                        if need then
                            known = true
                            Add(index, "live", row.name .. "随身 ×" .. row.carried
                                .. "，所需 ×" .. row.required .. "。", true)
                            if need.missing > 0 then
                                local next_step = row.name .. "还差 ×" .. need.missing
                                if need.unequip > 0 then next_step = next_step .. "，先从装备栏卸回 ×" .. need.unequip end
                                if need.fetch > 0 then next_step = next_step .. "，可从营地取回 ×" .. need.fetch end
                                Add(index, "blocker", next_step .. "。", true)
                            end
                            if row.last_seen and row.last_day then
                                Add(index, "history", row.name .. "第 " .. row.last_day .. " 天营地历史 ×"
                                    .. row.last_seen .. "，取用前先核实。", true)
                            elseif row.camp == nil and not exclude.camp then
                                Add(index, "unknown", row.name .. "营地数量待核实。")
                            end
                        end
                    end
                    if not known then Add(index, "unknown", "当前步骤缺少可核实的材料清单。", true) end
                    Add(index, "action", RouteImmediate(observed) or answer.detail)
                else
                    Add(index, "action", answer.text, true)
                end
            end
        elseif observed.routes then
            local first, second, complete = Rules.CompareRouteFacts(observed.routes, part.focused)
            if complete then
                Add(index, "progress", "两条主线均已结算。", true)
            else
                Add(index, "action", first.action, true)
                Add(index, first.blocker and "blocker" or first.unknown and "unknown" or "progress",
                    first.blocker or first.unknown or first.summary, true)
                if second then
                    Add(index, second.unknown and "unknown" or second.blocker and "blocker" or "progress",
                        second.unknown or second.blocker or second.summary, true)
                    Add(index, "action", second.action)
                end
            end
        elseif observed.recipe and observed.recipe.readiness then
            local facts = RecipeFacts(observed.recipe)
            Add(index, facts.kind, facts.assessment, true)
            for _, blocker in ipairs(facts.blockers) do Add(index, "blocker", blocker, true) end
            Add(index, "blocker", facts.tech_blocker, true)
            Add(index, "unknown", facts.unknown, true)
            Add(index, "action", facts.action, true)
        elseif observed.recipe then
            Add(index, "live", answer.text, true)
            Add(index, "action", answer.detail)
        else
            Add(index, "handbook", answer.text, true)
        end
    end
    return cards
end

return Q
