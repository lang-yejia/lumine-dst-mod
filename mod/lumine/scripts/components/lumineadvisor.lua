local Rules = require("paimon/advisor_rules")
local Facts = require("paimon/advisor_facts")
local Camp = require("paimon/advisor_camp")
local Guide = require("paimon/guide")
local Journey = require("paimon/advisor_journey")
local JourneyFacts = require("paimon/advisor_journey_facts")
local Summon = require("paimon/boss_summon")
local BossWorld = require("paimon/boss_world")

local CAMP_EVENTS = {"itemget", "itemlose", "stacksizechange", "onremove"}
local CAMP_INTERVAL = 3
local MARK_DURATION = 12

local Advisor = Class(function(self, inst)
    self.inst = inst
    self.completed, self.discovered = {}, {}
    self.declared, self.preview_declared, self.camp_watch = {}, {}, {}
    self.pause, self.quiet = false, false
    self.checkpoints, self.dismissed = {}, {}
    self.serial = 0
    self.on_stock_changed = function() self:InvalidateCamp() end

    inst:ListenForEvent("builditem", function(_, data)
        self.journey_cache = nil
        if data and data.item and data.item.prefab == Rules.GOALS.upgrade.recipe then
            self.completed.upgrade = true
            self.declared.upgrade = nil
        end
    end)
    for _, event in ipairs({"itemget", "itemlose", "equip", "unequip", "stacksizechange"}) do
        inst:ListenForEvent(event, function() self.journey_cache = nil end)
    end
    local function Leave()
        self:EndSession()
        self:ClearMark()
        self:WatchCamp({})
        self:InvalidateCamp()
    end
    inst:ListenForEvent("death", Leave)
    inst:ListenForEvent("player_despawn", Leave)
    inst:ListenForEvent("ms_playerreroll", Leave)
    inst:ListenForEvent("ms_playerseamlessswaped", Leave)
    inst:DoPeriodicTask(.5, function() self:Tick() end, .5)
end)

function Advisor:StartSession()
    self:EndSession()
    self.journey_cache = nil
    self.serial = self.serial + 1
    self.session = table.concat({Camp.Shard(), self.inst.GUID, tostring(self), self.serial}, ":")
    return self.session
end

function Advisor:EndSession()
    if self.agent_job then self.agent_job.close() end
    self.agent_sources, self.agent_confirmation = nil, nil
    self.handbook = nil
    self.preparation = nil
    if self.bridge then self.bridge:Reset() end
    self.session, self.context, self.preview_goal = nil, nil, nil
    self.preview_declared = {}
    self.last_view = nil
    self.query_source, self.query_sources, self.query_memory, self.question_view = nil, nil, nil, nil
end

function Advisor:InvalidateCamp()
    self.camp_cache = nil
end

function Advisor:WatchCamp(next_watch)
    for ent in pairs(self.camp_watch) do
        if not next_watch[ent] then
            for _, event in ipairs(CAMP_EVENTS) do self.inst:RemoveEventCallback(event, self.on_stock_changed, ent) end
        end
    end
    for ent in pairs(next_watch) do
        if not self.camp_watch[ent] then
            for _, event in ipairs(CAMP_EVENTS) do self.inst:ListenForEvent(event, self.on_stock_changed, ent) end
        end
    end
    self.camp_watch = next_watch
end

function Advisor:CampMarker()
    if self.camp_shard ~= Camp.Shard() then return end
    local world = TheWorld.components.lumineadvisorworld
    local marker = world and world.camps[self.inst.userid]
    if marker and marker:IsValid() and marker.camp_owner == self.inst.userid then return marker end
end

function Advisor:CampFacts(id, ingredients)
    local marker = self:CampMarker()
    if not marker then
        self:WatchCamp({})
        self:InvalidateCamp()
        local elsewhere = self.camp_shard and self.camp_shard ~= Camp.Shard()
        return nil, nil, elsewhere and "other_shard" or "none"
    end
    if #ingredients == 0 then
        self:WatchCamp({})
        self:InvalidateCamp()
        return nil, nil, "registered"
    end
    local cache = self.camp_cache
    if cache and cache.marker == marker and cache.id == id and GetTime() < cache.expires then
        return cache.stock, cache.sources, "verified", cache.craft_items
    end

    local wanted = {}
    for _, part in ipairs(ingredients) do wanted[part.id] = true end
    local stock, sources, watched, craft_items = Camp.Read(self.inst, marker, wanted)
    self:WatchCamp(watched)
    self.camp_cache = {id = id, marker = marker, stock = stock, sources = sources,
        craft_items = craft_items, expires = GetTime() + CAMP_INTERVAL}
    if #ingredients > 0 then
        self.camp_history = self.camp_history or {}
        local previous = Camp.History(self, id)
        local counts = {}
        local changed = false
        for _, part in ipairs(ingredients) do
            counts[part.id] = stock[part.id] or 0
            if not previous or previous.counts[part.id] ~= counts[part.id] then changed = true end
        end
        local day = Camp.Day()
        if changed and day then
            self.camp_history[id] = {shard = self.camp_shard, day = day, counts = counts}
        end
    end
    return stock, sources, "verified", craft_items
end

function Advisor:State()
    local world = TheWorld
    local journey = self.inst.components.luminejourney
    local hunger = self.inst.components.hunger
    local combat = self.inst.components.combat
    return {
        in_caves = world:HasTag("cave"), phase = world.state.phase,
        ghost = self.inst:HasTag("playerghost"),
        has_light = Facts.HasLight(self.inst), near_light = Facts.InLight(self.inst),
        has_food = Facts.HasFood(self.inst), low_hunger = hunger ~= nil and hunger:GetPercent() < .2,
        combat = combat ~= nil and combat.target ~= nil,
        first_night_done = journey ~= nil and journey.done.night == true,
        cave_done = journey ~= nil and journey.done.cave == true,
    }
end

function Advisor:Location(id)
    local spec = Rules.GOALS[id]
    if spec and spec.landmark then return Guide.AdvisorLocation(self.inst, spec.landmark, self.discovered) end
end

function Advisor:Declarations(id)
    if self.goal == id then
        self.declared[id] = self.declared[id] or {}
        return self.declared[id]
    end
    if self.preview_goal == id then return self.preview_declared end
end

function Advisor:SetContext(id)
    if self.context ~= id then self.handbook = nil end
    if self.context ~= id then self.preparation = nil end
    if self.bridge and self.context ~= id then self.bridge:Cancel() end
    if self.context ~= id then self.query_source, self.query_sources = nil, nil end
    if self.preview_goal ~= id then self.preview_goal, self.preview_declared = id, {} end
    self.context = id
end

function Advisor:SetDeclaration(id, prefab, amount)
    local view = self:View(id)
    if view.step == "complete" or type(amount) ~= "number" or amount ~= amount
        or amount < 0 or amount > Rules.MAX_DECLARATION or amount % 1 ~= 0 then return false end
    local declarations = self:Declarations(id)
    if not declarations then return false end
    local function SetForRecipe(facts)
        for _, part in ipairs(facts.ingredients or {}) do
            if part.id == prefab and (amount == 0 or part.can_declare or part.declared) then
                declarations[prefab] = amount > part.verified and amount or nil
                return true
            end
        end
    end
    if SetForRecipe(view.facts) then return true end
    for _, parent in ipairs(view.craft and view.craft.parents or {}) do
        if SetForRecipe(parent) then return true end
    end
    return false
end

function Advisor:GoalView(id, state)
    local spec = Rules.GOALS[id]
    if not spec then return end
    if spec.route then return self:JourneyView(id) end
    local boss = spec.boss
    state = state or ((boss or id == "upgrade") and {} or self:State())
    local target, arrived = self:Location(id)
    local journey = self.inst.components.luminejourney
    local world = TheWorld.components.lumineadvisorworld
    if (id == "first_night" and state.first_night_done)
        or (id == "caves" and (state.in_caves or state.cave_done))
        or (id == "ruins" and state.in_caves and arrived) then self.completed[id] = true end

    state.has_landmark = target ~= nil
    state.participated = boss ~= nil and journey ~= nil and journey.experienced[boss] == true
    state.complete = boss and journey ~= nil and journey.done[boss] == true
        or (not boss and self.completed[id] == true)
    state.recording = boss and journey and journey.records and journey.records:GuideStatus(boss) or nil
    state.facts = boss and Facts.Evidence(self.inst, spec.evidence) or Facts.Recipe(self.inst, spec.recipe)
    state.owned = state.facts.owned == true

    local materials = state.facts.ingredients or {}
    if id == "upgrade" and state.facts.available and not state.complete and not state.owned then
        state.crafting, materials = Facts.CraftingTree(self.inst, state.facts)
    end
    local stock, sources, camp, craft_items = self:CampFacts(id, materials)
    local craft_targets = {}
    local declarations = self:Declarations(id)
    local history = camp == "other_shard" and Camp.History(self, id)
    local function Annotate(facts)
        for _, part in ipairs(facts.ingredients or {}) do
            local stored = stock and (stock[part.id] or 0)
            local declared = not state.complete and declarations and declarations[part.id] or nil
            Rules.Material(part, stored, declared)
            if declared and declared <= part.verified then
                declarations[part.id] = nil
                Rules.Material(part, stored, nil)
            end
            local source = sources and sources[part.id]
            if craft_items and id == "upgrade" then
                part.camp_fetch, source = Camp.CraftStock(self.inst, craft_items[part.id])
                craft_targets[part.id] = source
            end
            if source then part.source = source.components.container and Facts.Name(source.prefab) or "营地地面" end
            if history then part.last_seen, part.last_day = history.counts[part.id], history.day end
            if state.complete or (not boss and id ~= "upgrade") then part.can_declare = false end
        end
    end
    if state.crafting then
        for _, facts in pairs(state.crafting) do Annotate(facts) end
    else
        Annotate(state.facts)
    end

    local step, material, craft = Rules.Plan(id, state)
    local pickup_targets = id == "upgrade" and craft_targets or sources
    local marker = step == "retrieve_camp" and pickup_targets and pickup_targets[material] or target
    local facts = state.facts
    if craft and state.crafting then
        craft.parents = {}
        for index = 1, #craft.chain - 1 do
            craft.parents[index] = state.crafting[craft.chain[index]]
        end
        facts = state.crafting[craft.recipe] or facts
    end
    return {
        id = id, title = spec.title, guide = craft and craft.guide or spec.guide, facts = facts, step = step, craft = craft,
        point = marker ~= nil, camp = camp, hint_item = material,
        boss = boss, participated = state.participated, recorded = state.complete,
        defeated = boss and world and world.defeated[boss] == true or false,
        alert = Rules.Survival(state),
    }, marker
end

function Advisor:JourneyPlans()
    local world = TheWorld
    local advisor = world.components.lumineadvisorworld
    local revision = advisor and advisor.journey_revision or 0
    local now = GetTime()
    local cache = self.journey_cache
    local day, shard = Camp.Day(), Camp.Shard()
    if cache and cache.revision == revision and cache.day == day and cache.shard == shard and now < cache.expires then
        return cache.plans, cache.facts
    end

    local in_caves = world:HasTag("cave")
    local facts = JourneyFacts.ReadWorld(world, self.inst, in_caves)
    JourneyFacts.Inventory(facts, self.inst)
    if advisor and facts.shadow_gate then advisor:RecordJourney("shadow_gate") end
    if self.inst.components.builder and not self.completed.upgrade then
        local craft = Facts.Recipe(self.inst, Rules.GOALS.upgrade.recipe)
        if craft.available and not craft.owned and craft.eligible and (craft.prototype or craft.known) and craft.has_materials then
            facts.upgrade_ready = "builder"
        end
    end
    local plans = {}
    for _, id in ipairs(Journey.ORDER) do
        local previous = self.checkpoints[id]
        if previous and (not day or previous.day > day) then previous = nil end
        local plan = Journey.Plan(id, facts, in_caves, previous)
        plans[id] = plan
        if plan.status ~= "remote" and day then
            self.checkpoints[id] = {
                status = plan.status, stage = plan.node and plan.node.id,
                day = day,
            }
        end
    end
    self.journey_cache = {plans = plans, facts = facts, revision = advisor and advisor.journey_revision or revision,
        day = day, shard = shard,
        expires = now + CAMP_INTERVAL}
    return plans, facts
end

function Advisor:BossSummonFacts(id, exclude_camp)
    local site = Summon.Read(id, self.inst)
    local ingredients = Summon.Ingredients(id, self.inst, site)
    local marker = not exclude_camp and self:CampMarker()
    if marker and #ingredients > 0 then
        local wanted = {}
        for _, part in ipairs(ingredients) do wanted[part.id] = true end
        local stock = Camp.Read(self.inst, marker, wanted)
        for _, part in ipairs(ingredients) do part.camp = stock[part.id] or 0 end
    end
    return site, ingredients
end

function Advisor:JourneyMaterials(node, observations)
    if node and node.id == "weaver" then
        local site = Summon.Read("stalker_atrium", self.inst)
        return Summon.Ingredients("stalker_atrium", self.inst, site), nil, site
    end
    local materials = {}
    local items = node and node.items
    local tiles = node and node.id == "floor" and observations.lunar_tiles_remaining
    if tiles and tiles > 0 then items = {{"wagpunk_floor_kit", tiles}} end
    for _, item in ipairs(items or {}) do
        if not (node.id == "organs" and observations.placed_offerings and observations.placed_offerings[item[1]]) then
            local part = Facts.Evidence(self.inst, item[1]).ingredients[1]
            part.required = item[2]
            materials[#materials + 1] = part
        end
    end
    return materials, tiles
end

function Advisor:RouteSummary()
    local plans, observations = self:JourneyPlans()
    local routes = {}
    for index, id in ipairs(Journey.ORDER) do
        local plan = plans[id]
        local node = plan.node
        local row = {goal = id, state = plan.status, title = node and node.title or Journey.GOALS[id].title,
            preparation = plan.preparation}
        if node then
            if node.guide then row.guide_source = plan.route .. "/" .. node.guide end
            if plan.status ~= "remote" and plan.status ~= "complete" then
                local materials, tiles, summon = self:JourneyMaterials(node, observations)
                row.action = tiles and "在隐士岛工作站制作基底扩展器，再按竞技场标记补铺。"
                    or node.text
                if summon then
                    row.action = "先在暗影中庭核实大门、骨架和夜间召唤条件。"
                    for _, fact in ipairs(Summon.AnswerFacts(summon, materials)) do
                        if fact.kind == "action" then row.action = fact.text; break end
                    end
                end
                for _, part in ipairs(materials) do
                    row.materials = row.materials or {}
                    row.materials[#row.materials + 1] = {item = part.id, name = part.name, required = part.required,
                        carried = part.carried, equipped = part.held}
                end
            elseif plan.preparation then
                row.action = node.text
            end
        end
        routes[index] = row
    end
    return {routes = routes}
end

function Advisor:JourneyView(id, exclude)
    local plans, observations = self:JourneyPlans()
    local spec = Rules.GOALS[id]
    local plan = plans[id]
    local node = plan.node
    local materials, tiles, summon = self:JourneyMaterials(node, observations)
    local stock_key = id .. ":" .. (node and node.id or "complete")
    local stock, sources, camp
    if not (exclude and exclude.camp) then stock, sources, camp = self:CampFacts(stock_key, materials) end
    local history = camp == "other_shard" and Camp.History(self, stock_key)
    local step, hint, marker = "journey", nil, nil
    local declarations = self:Declarations(id)
    for _, part in ipairs(materials) do
        local stored = stock and (stock[part.id] or 0)
        Rules.Material(part, stored, declarations and declarations[part.id])
        if history and history.counts[part.id] ~= nil then
            part.last_seen, part.last_day = history.counts[part.id], history.day
        end
        if part.declared and part.declared <= part.verified then
            declarations[part.id] = nil
            Rules.Material(part, stored)
        end
        if not marker and part.carried < part.required and sources and sources[part.id] then
            marker, hint, step = sources[part.id], part.id, "retrieve_camp"
            part.source = marker.components.container and Facts.Name(marker.prefab) or "营地地面"
        end
    end

    local statuses = {}
    for _, other in ipairs(Journey.ORDER) do
        statuses[#statuses + 1] = plans[other].status
    end
    local state = self:State()
    state.quiet, state.paused = self.quiet, self.pause
    local focused = Journey.GOALS[self.goal] and self.goal or (self.goal == nil and id or nil)
    local opportunity = focused and Journey.Opportunity(focused, plans[focused], observations, state, self.dismissed)
    local previous = plan.previous
    return {
        id = id, title = spec.title, camp = camp, step = step, point = marker ~= nil, hint_item = hint,
        guide = node and node.guide or (not node and (spec.route == "lunar" and "scion" or "abomination")),
        guide_kind = spec.route, guide_goal = node and node.open,
        recorded = plan.status == "complete", facts = {ingredients = materials},
        journey = {
            title = node and node.title or "原版终局已结算",
            text = tiles and ("竞技场还剩 " .. tiles .. " 格未铺。用隐士岛的工作站制作基底扩展器。")
                or (summon and Summon.Status(summon, materials))
                or (node and node.text or "此世界的原版终局记录已确认。"),
            statuses = statuses, source = plan.source,
            previous = previous and {day = previous.day, status = previous.status,
                title = Journey.StageTitle(plan.route, previous.stage)},
            opportunity = opportunity, quiet = self.quiet,
        },
    }, marker
end

function Advisor:View(id)
    id = Rules.GOALS[id] and id or self.goal or Rules.DEFAULT
    self:FinishBossGoal()
    local view, marker = self:GoalView(id)
    view.goal, view.paused = self.goal, self.pause
    view.analysis_available = self.analysis_available and self.analysis_available() == true or false
    return view, marker
end

function Advisor:Track(id)
    local spec = Rules.GOALS[id]
    if not spec or ((spec.boss or spec.route) and self:View(id).recorded) then return false end
    if self.goal and self.goal ~= id then self.declared[self.goal] = nil end
    if self.preview_goal == id and next(self.preview_declared) then
        self.declared[id] = self.preview_declared
        self.preview_declared = {}
    end
    self.goal, self.pause = id, false
    return true
end

function Advisor:ClearMark()
    if not self.mark then return end
    self.mark = nil
    if self.send_marker then self.send_marker() end
end

function Advisor:FinishBossGoal()
    local spec = Rules.GOALS[self.goal]
    local journey = self.inst.components.luminejourney
    if not (spec and spec.boss and journey and journey.done[spec.boss]) then return end
    if self.mark and self.mark.id == self.goal then self:ClearMark() end
    self.declared[self.goal] = nil
    if self.preview_goal == self.goal then self.preview_declared = {} end
    self.goal, self.pause = nil, false
end

function Advisor:Point(view, target)
    if not target or not target:IsValid() then return false end
    self:ClearMark()
    local x, y, z = target.Transform:GetWorldPosition()
    self.mark = {id = view.id, ent = target, item = view.hint_item, expires = GetTime() + MARK_DURATION}
    if self.send_marker then self.send_marker(x, y, z, MARK_DURATION) end
    return true
end

function Advisor:Tick()
    if not self.inst:IsValid() or self.inst:HasTag("playerghost") or self.inst._paimon_departing then return end
    self:FinishBossGoal()
    if self.mark then
        local mark = self.mark
        if GetTime() >= mark.expires or not mark.ent:IsValid()
            or (mark.item and not Camp.Contains(self.inst, self:CampMarker(), mark.ent, mark.item))
            or (not mark.item and self:Location(mark.id) ~= mark.ent) then
            self:ClearMark()
        elseif mark.item then
            local view = self:View(mark.id)
            if view.hint_item ~= mark.item or view.step ~= "retrieve_camp" then self:ClearMark() end
        end
    end
    if self.session and self.publish then
        local view = self:View(self.context)
        self.publish("view", view)
        if self.preparation then self.preparation.tick() end
        if self.agent_job then self.agent_job.tick() end
        if self.bridge then self.bridge:Tick() end
    elseif self.goal and not self.pause then
        if Journey.GOALS[self.goal] then
            self:JourneyPlans()
            if not self.mark and next(self.camp_watch) then
                self:WatchCamp({})
                self:InvalidateCamp()
            end
        else
            self:View(self.goal)
        end
    elseif not self.mark and next(self.camp_watch) then
        self:WatchCamp({})
        self:InvalidateCamp()
    end
end

function Advisor:OnSave()
    return {version = Rules.VERSION, goal = self.goal, pause = self.pause, quiet = self.quiet,
        agent_memory = self.agent_memory,
        completed = self.completed, discovered = self.discovered, declared = self.declared,
        camp_shard = self.camp_shard, camp_history = self.camp_history, lunar_rift_observation = self.lunar_rift_observation,
        journey = {version = Journey.VERSION, checkpoints = self.checkpoints, dismissed = self.dismissed}}
end

function Advisor:OnLoad(data)
    if type(data) ~= "table" or (data.version ~= 1 and data.version ~= 2 and data.version ~= Rules.VERSION) then return end
    self.agent_memory = data.agent_memory and require("paimon/integrated").Load(data.agent_memory) or nil
    self.journey_cache = nil
    self.goal = Rules.GOALS[data.goal] and data.goal or nil
    self.pause, self.quiet = data.pause == true, data.quiet == true
    self.camp_shard = type(data.camp_shard) == "string" and data.camp_shard or nil
    self.camp_history = type(data.camp_history) == "table" and data.camp_history or nil
    self.lunar_rift_observation = BossWorld.Load(data.lunar_rift_observation)
    local history = data.journey
    if type(history) == "table" and history.version == Journey.VERSION then
        for id, spec in pairs(Journey.GOALS) do
            local entry = type(history.checkpoints) == "table" and history.checkpoints[id]
            if type(entry) == "table" and type(entry.day) == "number" and entry.day >= 1 and entry.day % 1 == 0
                and (entry.status == "complete" or ((entry.status == "active" or entry.status == "aftermath"
                    or entry.status == "robot_defeated") and Journey.StageTitle(spec.route, entry.stage))) then
                self.checkpoints[id] = {stage = entry.status ~= "complete" and entry.stage or nil,
                    day = entry.day, status = entry.status}
            end
        end
        for id in pairs(Journey.NOTICES) do
            self.dismissed[id] = type(history.dismissed) == "table" and history.dismissed[id] == true or nil
        end
    end
    for _, id in ipairs(Rules.ORDER) do
        self.completed[id] = type(data.completed) == "table" and data.completed[id] == true or nil
    end
    if type(data.discovered) == "table" then
        for key, confirmed in pairs(data.discovered) do
            if type(key) == "string" and #key <= 100 and confirmed == true then self.discovered[key] = true end
        end
    end
    local saved = self.goal and type(data.declared) == "table" and data.declared[self.goal]
    if type(saved) == "table" then
        self.declared[self.goal] = {}
        for prefab, amount in pairs(saved) do
            if type(prefab) == "string" and #prefab <= 64 and type(amount) == "number"
                and amount > 0 and amount <= Rules.MAX_DECLARATION and amount % 1 == 0 then
                self.declared[self.goal][prefab] = amount
            end
        end
    end
end

return Advisor
