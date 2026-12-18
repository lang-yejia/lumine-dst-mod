local Camp = require("paimon/advisor_camp")
local C = require("paimon/config")
local Rules = require("paimon/advisor_rules")
local Bridge = require("paimon/bridge")
local Contract = require("paimon/bridge_contract")
local Query = require("paimon/advisor_query")
local BossWorld = require("paimon/boss_world")
local Preparation = require("paimon/preparation")
local Handbook = require("paimon/handbook")
local GuideIndex = require("journey/expedition_index")
local json = require("json")

local M = {}
local NS = "LUMINE_ADVISOR"
local MAX_QUESTION = 600
local BRIDGE_URL = "http://127.0.0.1:17654/"

local function IsRoute(id)
    return id == "journey_lunar" or id == "journey_shadow"
end

local function PlayerOK(owner)
    return owner and owner:IsValid() and owner.userid and owner:HasTag("lumine")
        and not owner:HasAnyTag("playerghost", "INLIMBO") and not owner._paimon_departing
        and not (owner.components.health and owner.components.health:IsDead())
end

local function NearbyPaimon(owner)
    local pet = owner._paimon
    return pet and pet:IsValid() and pet.owner == owner and not pet._dormant
        and not pet:HasAnyTag("NOCLICK", "INLIMBO")
        and owner:GetDistanceSqToInst(pet) <= C.BAG_OPEN_DISTANCE^2
end

local function ResolveSource(reference)
    local jump = type(reference) == "table" and reference.jump
    if type(jump) ~= "table" or type(jump.kind) ~= "string" or type(jump.id) ~= "string"
        or reference.source_id ~= jump.kind .. "/" .. jump.id then return end
    return GuideIndex.Entry(jump.kind, jump.id)
end

function M.Install(G, hooks, options)
    local update = hooks.GetClientModRPC
    local function Send(owner, state, kind, value)
        if kind == "answer" or kind == "bridge" then value.request_seq = state.question_seq end
        hooks.SendModRPCToClient(update(NS, "update"), owner.userid, state.session, kind, json.encode(value))
    end

    local function Revision(state, view)
        state.question_view = view
        local snapshot = json.encode(view)
        local changed = snapshot ~= state.last_view
        if changed then
            state.last_view = snapshot
            state.revision = (state.revision or 0) + 1
        end
        view.revision = state.revision
        return changed
    end

    local function BridgeAllowed(owner)
        return options.bridge_enabled and G.TheSim and G.TheSim.QueryServer and G.AllPlayers and #G.AllPlayers == 1
            and (G.ThePlayer == owner or (G.TheNet and G.TheNet:GetIsServerOwner(owner.userid)))
    end

    local function BindBridge(owner, state)
        state.bridge_load = tostring(state):gsub("[^%w]", "") .. "t" .. math.floor(G.GetTime() * 1000)
        state.bridge = Bridge.New({
            clock = G.GetTime, json = json,
            query = function(body, callback, version)
                G.TheSim:QueryServer(BRIDGE_URL .. (version == 3 and "v3/exchange" or "v2/exchange"), callback, "POST", body)
            end,
            current = function(job, scope_only)
                if not PlayerOK(owner) or not BridgeAllowed(owner) or not state.session
                    or state.serial ~= job.scope.window or Camp.Shard() ~= job.scope.shard
                    or state.context ~= (job.query_context or job.goal) then return end
                if scope_only then return true end
                if job.query then
                    local view = Contract.QueryView(state, job.query)
                    view.revision = state.revision
                    return view
                end
                if job.ai then return {id = job.goal, revision = state.revision} end
                local view = state:View(state.context)
                Revision(state, view)
                if job.protocol == 3 or state.revision == job.revision then return view end
            end,
            routes = function() return state:RouteSummary() end,
            resolve = ResolveSource,
            remember = function(evidence)
                for _, part in ipairs(evidence.parts) do BossWorld.Remember(state, part) end
            end,
            publish = function(result)
                if result.query_answer then state.query_source = ResolveSource(result.query_ref) end
                state.query_sources = result.query_refs
                result.query_ref, result.query_refs = nil, nil
                Send(owner, state, "bridge", result)
            end,
        })
    end

    hooks.AddPlayerPostInit(function(owner)
        if not G.TheWorld.ismastersim or not owner:HasTag("lumine") then return end
        owner:AddComponent("lumineadvisor")
        local state = owner.components.lumineadvisor
        state.analysis_available = function() return BridgeAllowed(owner) end
        state.publish = function(kind, view, force)
            local changed = Revision(state, view)
            if changed or force then Send(owner, state, kind, view) end
        end
        state.send_marker = function(x, y, z, duration)
            if owner.userid then
                hooks.SendModRPCToClient(update(NS, "marker"), owner.userid, x or 0, y or 0, z or 0, duration or 0)
            end
        end
    end)

    hooks.AddModRPCHandler(NS, "interact", function(owner, action, session, argument, amount, revision, request_seq)
        if not PlayerOK(owner) then return end
        local state = owner.components.lumineadvisor
        if not state then return end
        if action == "open" then
            if not NearbyPaimon(owner) or G.GetTime() < (state.next_open or 0) then return end
            state.next_open = G.GetTime() + .5
            state:StartSession()
            state:SetContext(state.goal or Rules.DEFAULT)
            state.publish("open", state:View(state.context), true)
            return
        end
        if type(session) ~= "string" or not state.session or session ~= state.session then return end
        if action == "close" then state:EndSession(); return end
        if G.GetTime() < (state.next_interact or 0) then return end
        state.next_interact = G.GetTime() + .20

        if action == "agent_memory" then
            if not options.ai_planner or not BridgeAllowed(owner) or state.agent_job then return end
            local result = require("paimon/integrated").Memory(state, argument, amount, G.GetTime)
            Send(owner, state, "agent_memory", result)
            return
        end
        if action == "agent" or action == "ask" or action == "analyze" or action == "handbook"
            or action == "prepare" or action == "preview" then
            if state.agent_job then state.agent_job.close() end
            state.agent_sources, state.agent_confirmation = nil, nil
        end

        if action == "prepare" or action == "prepare_confirm" then
            if not options.ai_planner or not BridgeAllowed(owner) or state.context ~= Preparation.goal then return end
            if action == "prepare_confirm" then
                if not state.preparation or not state.preparation.confirm(argument) then
                    Send(owner, state, "notice", {text = "这条准备计划已失效，请重新制定。"})
                end
                return
            end
            if argument ~= Preparation.target then return end
            state.handbook = nil
            if not state.bridge then BindBridge(owner, state) end
            state.bridge:Cancel()
            state.bridge:ClearAIContext()
            state.query_source, state.query_sources = nil, nil
            state.question_seq = type(request_seq) == "number" and request_seq > 0 and request_seq or nil
            Preparation.Start(state, {
                clock = G.GetTime,
                allowed = function() return PlayerOK(owner) and BridgeAllowed(owner) end,
                publish = function(data) Send(owner, state, "bridge", data) end,
                query = function(body, callback)
                    G.TheSim:QueryServer(BRIDGE_URL .. "v4/prepare", callback, "POST", body)
                end,
            })
            return
        end
        if action == "ask" or action == "analyze" or action == "handbook" or action == "agent" then
            if type(argument) ~= "string" or #argument > MAX_QUESTION or not argument:find("%S")
                or argument:find("[%z\1-\8\11\12\14-\31]") then return end
            state.preparation, state.handbook = nil, nil
            state.question_seq = options.ai_planner and type(request_seq) == "number" and request_seq > 0
                and request_seq or nil
            local analysis = action == "analyze"
            local shard = Camp.Shard()
            if action == "agent" then
                if not options.ai_planner or not BridgeAllowed(owner) then return end
                if not state.bridge then BindBridge(owner, state) end
                state.bridge:Cancel()
                state.bridge:ClearAIContext()
                state.query_source, state.query_sources = nil, nil
                require("paimon/integrated").Start(state, argument, {
                    clock = G.GetTime,
                    allowed = function() return PlayerOK(owner) and BridgeAllowed(owner) end,
                    publish = function(data) Send(owner, state, "bridge", data) end,
                    query = function(body, callback)
                        G.TheSim:QueryServer(BRIDGE_URL .. "v6/agent", callback, "POST", body)
                    end,
                })
                return
            end
            if action == "handbook" then
                if not options.ai_planner or not BridgeAllowed(owner) then return end
                if state.bridge then state.bridge:Cancel(); state.bridge:ClearAIContext() end
                state.query_source, state.query_sources = nil, nil
                Handbook.Start(state, argument, {
                    clock = G.GetTime,
                    allowed = function() return PlayerOK(owner) and BridgeAllowed(owner) end,
                    publish = function(data) Send(owner, state, "bridge", data) end,
                    query = function(body, callback)
                        G.TheSim:QueryServer(BRIDGE_URL .. "v5/handbook", callback, "POST", body)
                    end,
                })
                return
            end
            if analysis and options.ai_planner then
                state.query_source, state.query_sources = nil, nil
                local view = state.question_view
                if not view or view.id ~= state.context then view = state:View(state.context) end
                Revision(state, view)
                local available = BridgeAllowed(owner)
                Send(owner, state, "answer", {view = view,
                    answer_status = available and "planning" or "unavailable",
                    text = available and "派蒙正在分析问题。" or "AI 分析暂不可用，可使用离线问答。"})
                if available then
                    if not state.bridge then BindBridge(owner, state) end
                    state.bridge:Start({load = state.bridge_load, shard = shard, window = state.serial},
                        state.revision, Query.BUNDLE, argument, {ai = true}, view.id)
                elseif state.bridge then
                    state.bridge:Cancel()
                    state.bridge:ClearAIContext()
                end
                return
            end
            if options.ai_planner and state.bridge then state.bridge:ClearAIContext() end
            local local_lookup = not options.ai_planner and BridgeAllowed(owner)
            local memory = state.query_memory
            local query, clarify, compare = Query.Resolve(argument, memory and memory.shard == shard and memory.query,
                state.context)
            compare = compare == true
            state.query_source, state.query_sources = nil, nil
            if query or clarify then
                if state.bridge then state.bridge:Cancel() end
                local view = state.question_view
                if not view or view.id ~= state.context then view = state:View(state.context) end
                Revision(state, view)
                if not query then
                    state.query_memory = nil
                    Send(owner, state, "answer", {view = view, text = clarify})
                    return
                end
                state.query_memory = {query = query, shard = shard}
                local evidence = Contract.QueryView(state, query).evidence
                BossWorld.Remember(state, evidence)
                if evidence.parts then
                    state.query_sources = {}
                    for index, part in ipairs(evidence.parts) do
                        BossWorld.Remember(state, part)
                        state.query_sources[index] = part.reference
                    end
                end
                local entry = ResolveSource(evidence.reference)
                state.query_source = entry
                Send(owner, state, "answer", {view = view, query_answer = Query.Answer(query, evidence),
                    source = entry and entry.title})
                if local_lookup then
                    if not state.bridge then BindBridge(owner, state) end
                    state.bridge:Start({load = state.bridge_load, shard = shard, window = state.serial},
                        state.revision, Query.ToolGoal(query), argument, analysis and {compare = false} or nil, view.id, query)
                end
                return
            end
            state.query_memory = nil
            local id = Rules.Recognize(argument, state.context or state.goal)
            if compare then
                id = IsRoute(state.context) and state.context or (IsRoute(state.goal) and state.goal or Rules.DEFAULT)
            end
            if id then
                if state.context ~= id then state:ClearMark() end
                state:SetContext(id)
            end
            local view = state:View(state.context)
            Revision(state, view)
            local text = compare and Rules.CompareRoutes(state:RouteSummary().routes, view.id)
                or id and ("已按当前进度核对「" .. view.title .. "」。")
                or "可以问月亮主线、暗影主线、首领、制作或探索。"
            Send(owner, state, "answer", {view = view, text = text, comparison = compare})
            if local_lookup and (analysis or not compare) then
                if not state.bridge then BindBridge(owner, state) end
                state.bridge:Start({load = state.bridge_load, shard = Camp.Shard(), window = state.serial},
                    state.revision, view.id, argument, analysis and {compare = compare, tracked = state.goal} or nil)
            elseif state.bridge then
                state.bridge:Cancel()
            end
            return
        end

        if action == "preview" and Rules.GOALS[argument] then
            if state.context ~= argument then state:ClearMark() end
            state:SetContext(argument)
        elseif action == "track" and argument == state.context then
            local view = state:View(state.context)
            local current = state.revision
            if revision ~= current or Revision(state, view) then
                state.publish("view", state:View(state.context), true)
                return
            end
            state:ClearMark()
            if not state:Track(argument) then return end
        elseif action == "pause" and state.goal and (argument == "on" or argument == "off") then
            state.pause = argument == "on"
            state:ClearMark()
        elseif action == "quiet" and (argument == "on" or argument == "off") then
            state.quiet = argument == "on"
        elseif action == "bridge_source" then
            local part = type(argument) == "string" and tonumber(argument)
            local entry = part and state.query_sources and ResolveSource(state.query_sources[part])
                or not part and (state.query_source or (state.bridge and state.bridge:Citation()))
            if entry then options.open_guide(owner, entry.step_id or entry.id or "overview", entry.kind) end
            return
        elseif action == "analysis_track" then
            local goal = state.bridge and state.bridge:TakeCandidate(argument, state.goal)
            if not goal or not state:Track(goal) then
                Send(owner, state, "notice", {text = "这条追踪建议已失效，可以按当前进度重新分析。"})
                return
            end
            state:ClearMark()
            state:SetContext(goal)
        elseif action == "guide" then
            local view = state:View(state.context)
            if view.guide_goal then
                state:ClearMark()
                state:SetContext(view.guide_goal)
            elseif view.guide then
                local kind = view.guide_kind or (view.boss and view.step == "challenge_boss" and "boss" or nil)
                options.open_guide(owner, view.guide, kind)
                return
            end
        elseif action == "declare" or action == "point" or action == "opportunity" or action == "dismiss" then
            if action == "declare" then state:InvalidateCamp() end
            local view, target = state:View(state.context)
            local current = state.revision
            if revision ~= current or Revision(state, view) then
                state.publish("view", state:View(state.context), true)
                return
            end
            if action == "declare" then
                if type(argument) ~= "string" or not state:SetDeclaration(view.id, argument, amount) then return end
            elseif action == "point" then
                if view.hint_item and not Camp.Contains(owner, state:CampMarker(), target, view.hint_item) then
                    state:InvalidateCamp()
                    state.publish("view", state:View(state.context), true)
                    return
                end
                if state:Point(view, target) then Send(owner, state, "pointed", {}); return end
            else
                local opportunity = view.journey and view.journey.opportunity
                if not opportunity or opportunity.id ~= argument then return end
                if action == "dismiss" then
                    state.dismissed[opportunity.id] = true
                else
                    state:ClearMark()
                    state:SetContext(opportunity.goal)
                end
            end
        else
            return
        end
        state.publish("view", state:View(state.context), true)
    end)

    hooks.AddClientModRPCHandler(NS, "marker", function(x, y, z, duration)
        local owner = G.ThePlayer
        if owner and owner:IsValid() and owner.HUD then
            G.require("widgets/lumine_advisor_marker").Show(owner, x, y, z, duration)
        end
    end)

    hooks.AddClientModRPCHandler(NS, "update", function(session, kind, data)
        local owner = G.ThePlayer
        if not owner or not owner:IsValid() or not owner.HUD or owner:HasTag("playerghost")
            or type(data) ~= "string" or #data > 8192 then return end
        local ok, payload = pcall(json.decode, data)
        if not ok or type(payload) ~= "table" then return end
        local screen = owner._lumine_advisor_screen
        if kind == "open" then
            if screen then screen.session = session; screen:Receive("view", payload); return end
            G.TheFrontEnd:PushScreen(G.require("screens/lumine_advisor_screen")(owner, session, payload))
        elseif screen and screen.session == session then
            screen:Receive(kind, payload)
        end
    end)

    M.Request = function(action, session, argument, amount, revision, request_seq)
        hooks.SendModRPCToServer(hooks.GetModRPC(NS, "interact"),
            action, session or "", argument or "", amount or 0, revision or 0, request_seq or 0)
    end
end

return M
