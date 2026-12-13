local Bridge = require("paimon/bridge")
local Contract = require("paimon/bridge_contract")
local Version = require("paimon/bridge_revision")

local function Fixture()
    local state = {time = 0, revision = 4, visible = true, messages = {}, answers = {}, stored = {}}
    local view = {id = "journey_shadow", step = "journey", title = "暗影憎恶", guide = "abomination", revision = 4,
        guide_kind = "shadow", facts = {ingredients = {}},
        journey = {title = "踩下眼睛", text = "检查原版返程出口。", previous = {day = 24, title = "准备祭品"}}}
    local json = {}
    function json.encode(value)
        local token = tostring(#state.stored + 1)
        state.stored[#state.stored + 1] = value
        return token
    end
    function json.decode(token) return assert(state.stored[tonumber(token)], "malformed test response") end
    state.bridge = Bridge.New({
        clock = function() return state.time end,
        json = json,
        query = function(body, callback) state.messages[#state.messages + 1] = {json.decode(body), callback} end,
        current = function(job, scope_only)
            if state.visible and (scope_only or job.protocol == 3 or state.revision == job.revision) then
                view.revision = state.revision
                return view
            end
        end,
        routes = function() return state.routes end,
        resolve = function(ref)
            if type(ref) == "table" and ref.source_id == "shadow/abomination" then
                return {title = "暗影憎恶", body = "原版手册出处", kind = "shadow", step_id = "abomination"}
            end
        end,
        publish = function(value) state.answers[#state.answers + 1] = value end,
    })
    state.view = view
    function state:Start(analysis, scope, question)
        self.bridge:Start(scope or {load = "test", shard = "2", window = 1},
            self.revision, view.id, question or "我下一步做什么", analysis)
    end
    function state:Reply(index, kind, overrides)
        local message = assert(self.messages[index])
        local response = {kind = kind, protocol_version = message[1].protocol_version, mod_version = Version.mod_version,
            content_rev = Version.content_rev, scope = message[1].scope, request_id = message[1].request_id,
            fact_rev = message[1].fact_rev}
        for key, value in pairs(overrides or {}) do response[key] = value end
        message[2](json.encode(response), true, 200)
    end
    return state
end

return function(test)
    test("P2 mock exchange polls, scopes a tool read, and links a local source", function()
        local state = Fixture()
        state:Start()
        assert(state.messages[1][1].kind == "start")
        state:Reply(1, "pending")
        state.time = .5
        state.bridge:Tick()
        assert(#state.messages == 1)
        state.time = 1
        state.bridge:Tick()
        assert(state.messages[2][1].kind == "poll")
        state:Reply(2, "tool_request", {call_id = "lookup-1", tool = "get_progress", tool_version = 1,
            args = {goal = "journey_shadow"}})
        local result = state.messages[3][1]
        assert(result.kind == "tool_result" and result.result.previous_day == 24)
        assert(result.result.guide_source == "shadow/abomination" and result.result.confirmed == false)
        state:Reply(3, "answer", {mode = "mock", fact = "当前建议：踩下眼睛。",
            references = {{source_id = "shadow/abomination"}}})
        assert(state.answers[1].source == "暗影憎恶" and state.answers[1].excerpt == "原版手册出处")
        assert(state.bridge:Citation().step_id == "abomination")
    end)

    test("P2 ignores duplicate and superseded callbacks", function()
        local state = Fixture()
        state:Start()
        state:Start()
        assert(state.messages[2][1].kind == "cancel")
        state:Reply(1, "pending")
        assert(not state.bridge.job.poll_at)
        state:Reply(3, "answer", {mode = "mock", fact = "", references = {}})
        state:Reply(3, "answer", {mode = "mock", fact = "迟到", references = {}})
        assert(#state.answers == 1 and state.answers[1].fact == "")
    end)

    test("P2 recovers from ports, malformed JSON, version mismatch, and timeouts", function()
        for _, reason in ipairs({"port", "json", "version", "timeout"}) do
            local state = Fixture()
            state:Start()
            if reason == "port" then
                state.messages[1][2](nil, false, 0)
            elseif reason == "json" then
                state.messages[1][2]("not-json", true, 200)
            elseif reason == "version" then
                state:Reply(1, "pending", {content_rev = "other"})
            else
                state.time = 13
                state.bridge:Tick()
            end
            assert(not state.bridge.job and state.answers[1].unavailable)
        end
    end)

    test("P2 retries a busy start once under the same request identity", function()
        local state = Fixture()
        state:Start()
        state.messages[1][2]("", false, 409)
        state.time = 1
        state.bridge:Tick()
        assert(state.messages[2][1].request_id == state.messages[1][1].request_id)
        state.messages[2][2]("", false, 409)
        assert(state.answers[1].unavailable and state.messages[3][1].kind == "cancel")
    end)

    test("P2 drops stale facts and refuses responses after leaving the window", function()
        local state = Fixture()
        state:Start()
        state.revision = 5
        state:Reply(1, "answer", {mode = "mock", fact = "旧结论", references = {}})
        assert(state.answers[1].unavailable and not state.bridge.job)
        state:Start()
        state.visible = false
        state.bridge:Cancel()
        state:Reply(3, "answer", {mode = "mock", fact = "旧窗口", references = {}})
        assert(#state.answers == 1 and not state.bridge:Citation())
    end)

    test("P2 rejects write tools, foreign targets, unexpected args and forged citations", function()
        for _, options in ipairs({{tool = "track_goal", args = {goal = "journey_shadow"}},
            {tool = "get_progress", args = {goal = "journey_lunar"}},
            {tool = "get_inventory", args = {goal = "journey_shadow", radius = 10000}}}) do
            local state = Fixture()
            state:Start()
            options.call_id, options.tool_version = "lookup-1", 1
            state:Reply(1, "tool_request", options)
            assert(state.answers[1].unavailable and state.messages[2][1].kind == "cancel")
        end
        local state = Fixture()
        state:Start()
        state:Reply(1, "answer", {mode = "mock", fact = "", references = {{source_id = "boss/fake"}}})
        assert(state.answers[1].unavailable and not state.bridge:Citation())
    end)

    test("P2 contract exports only bounded current material counts and separately labels declarations", function()
        local parts = {}
        for index = 1, 8 do
            parts[index] = {id = "part" .. index, name = "材料", required = 2, carried = 1, held = 0,
                declared = 2, last_day = 3, last_seen = 5, x = 12345}
        end
        local view = {id = "journey_lunar", title = "旅行目标", facts = {ingredients = parts}, step = "journey"}
        local result = Contract.Read("get_inventory", view)
        assert(#result.materials == 5 and result.materials[1].declared == 2)
        assert(not result.materials[1].x and not result.materials[1].camp and result.materials[1].last_seen == 5)
        assert(not Contract.Read("get_recipe_path", view) and not Contract.Read("search_guide", view))
    end)

    test("recipe wire data keeps the native action item and counts open-container stock only once", function()
        local parts = {}
        for index = 1, 6 do
            parts[index] = {id = "part" .. index, name = "材料", required = 3, carried = 0,
                usable = 1, held = 1, camp = 2, camp_fetch = 1}
        end
        local view = {id = "upgrade", title = "制作目标", step = "equipped", hint_item = "part6",
            facts = {ingredients = parts, name = "当前配方", station = "炼金引擎"}}
        for _, name in ipairs({"get_recipe_path", "get_inventory", "get_preconditions"}) do
            local result = Contract.Read(name, view)
            assert(#result.materials == 5 and result.materials[1].item == "part6")
            assert(result.recipe_action.step == "equipped" and result.recipe_action.name == "当前配方")
            local need = result.materials[1].need
            assert(need.missing == 2 and need.unequip == 1 and need.fetch == 1 and need.remaining == 0)
        end
    end)

    test("P3 rechecks the actual cited facts and rejects changed material or fabricated evidence", function()
        local function Check(changed, citations)
            local state = Fixture()
            state:Start({compare = false})
            state:Reply(1, "tool_request", {call_id = "read-1", tool = "get_progress", tool_version = 1,
                args = {goal = state.view.id}})
            state.view.facts.ingredients[1] = {id = "vault_key", name = "钥石", required = 1, carried = 0, held = 0}
            state:Reply(2, "tool_request", {call_id = "read-2", tool = "get_inventory", tool_version = Contract.tools.get_inventory.version,
                args = {goal = state.view.id}})
            state.revision = 5
            if changed then state.view.facts.ingredients[1].carried = 1 end
            state:Reply(3, "answer", {mode = "mock_analysis", outcome = "answer", topic = "materials",
                fact = "测试", used_calls = citations, references = {}})
            return state.answers[1]
        end
        assert(Check(false, {"read-1", "read-2"}).analysis)
        assert(Check(true, {"read-1", "read-2"}).unavailable)
        assert(Check(false, {"read-1", "read-9"}).unavailable)
    end)

    test("P3 remembers a bounded topic in the current window and drops it on close", function()
        local state = Fixture()
        state:Start({compare = false})
        state:Reply(1, "tool_request", {call_id = "read-1", tool = "get_progress", tool_version = 1,
            args = {goal = state.view.id}})
        state:Reply(2, "answer", {mode = "mock_analysis", outcome = "answer", topic = "materials",
            fact = "测试", used_calls = {"read-1"}, references = {}})
        state:Start({compare = false})
        assert(state.messages[3][1].previous_topic == "materials")
        state.bridge:Reset()
        state:Start({compare = false})
        assert(state.messages[5][1].previous_topic == "")
    end)

    test("P3 follows the same topic with fresh inventory and isolates other goals and shards", function()
        local state = Fixture()
        local scope = {load = "test", shard = "2", window = 1}
        local part = {id = "dreadstone", name = "绝望石", required = 5, carried = 2, held = 0, camp = 3}
        state.view.facts.ingredients[1] = part
        local function Turn(where, question, topic, expected_previous)
            local first = #state.messages + 1
            state:Start({compare = false}, where, question)
            assert(state.messages[first][1].previous_topic == expected_previous)
            state:Reply(first, "tool_request", {call_id = "read-1", tool = "get_progress",
                tool_version = Contract.tools.get_progress.version, args = {goal = state.view.id}})
            state:Reply(first + 1, "tool_request", {call_id = "read-2", tool = "get_inventory",
                tool_version = Contract.tools.get_inventory.version, args = {goal = state.view.id}})
            local result = state.messages[first + 2][1]
            assert(result.result.materials[1].carried == part.carried and result.observed_rev == state.revision)
            state:Reply(first + 2, "answer", {mode = "mock_analysis", outcome = "answer", topic = topic,
                fact = "已按当前随身数量核实", used_calls = {"read-1", "read-2"}, references = {}})
            assert(state.answers[#state.answers].analysis)
        end
        Turn(scope, "我还缺什么材料", "materials", "")
        part.carried, part.camp, state.revision = 4, 1, 5
        Turn(scope, "那还差几个", "materials", "materials")
        state.view.id = "journey_lunar"
        Turn(scope, "下一步", "progress", "")
        state.view.id = "journey_shadow"
        Turn(scope, "然后呢", "materials", "materials")
        Turn({load = "test", shard = "1", window = 1}, "然后呢", "progress", "")
    end)

    test("P3 ignores a late reply after expiry and accepts the next request", function()
        local state = Fixture()
        state:Start({compare = false})
        state.time = 13
        state.bridge:Tick()
        assert(state.answers[1].unavailable)
        state:Start({compare = false})
        state:Reply(1, "pending")
        assert(not state.bridge.job.poll_at and #state.answers == 1)
        state:Reply(3, "tool_request", {call_id = "read-1", tool = "get_progress",
            tool_version = Contract.tools.get_progress.version, args = {goal = state.view.id}})
        state:Reply(4, "answer", {mode = "mock_analysis", outcome = "answer", topic = "progress",
            fact = "新的建议", used_calls = {"read-1"}, references = {}})
        assert(#state.answers == 2 and state.answers[2].fact == "新的建议")
    end)

    test("P3 sends actual planning mode after rechecking both routes", function()
        for _, mode in ipairs({"model_analysis", "rule_analysis", "rule_fallback", "unknown"}) do
            local state = Fixture()
            state.routes = {routes = {{goal = "journey_lunar", state = "active", title = "开启月亮裂隙",
                materials = {{item = "alterguardianhatshard", carried = 1}}},
                {goal = "journey_shadow", state = "remote", title = "回洞穴"}}}
            state:Start({compare = true})
            state:Reply(1, "tool_request", {call_id = "read-1", tool = "get_route_summary",
                tool_version = Contract.tools.get_route_summary.version, args = {goal = state.view.id}})
            if mode == "rule_analysis" then
                state.routes = {routes = {{goal = "journey_lunar", state = "active", title = "开启月亮裂隙",
                    materials = {{item = "alterguardianhatshard", carried = 0}}}, state.routes.routes[2]}}
            end
            state:Reply(2, "answer", {mode = mode, outcome = "answer", topic = "compare",
                fact = "先推进月亮线。", used_calls = {"read-1"}, references = {}})
            if mode == "unknown" or mode == "rule_analysis" then
                assert(state.answers[1].unavailable)
            else
                assert(state.answers[1].analysis and state.answers[1].mode == mode)
            end
        end
    end)

    test("P3 tracking proposals require comparison permission and live single-use confirmation", function()
        local state = Fixture()
        state.routes = {routes = {{goal = "journey_lunar", state = "active", title = "三座祭坛"},
            {goal = "journey_shadow", state = "complete", title = "暗影憎恶"}}}
        state:Start({compare = false})
        local request = {call_id = "read-1", tool = "get_route_summary", tool_version = Contract.tools.get_route_summary.version,
            args = {goal = state.view.id}}
        state:Reply(1, "tool_request", request)
        assert(state.answers[1].unavailable)
        state:Start({compare = true, tracked = "journey_shadow"})
        state:Reply(3, "tool_request", request)
        state:Reply(4, "answer", {mode = "mock_analysis", outcome = "answer", topic = "compare",
            fact = "测试", used_calls = {"read-1"}, references = {}, track_goal = "journey_lunar"})
        local proposal = assert(state.answers[2].candidate)
        assert(state.bridge:TakeCandidate(proposal.id, "journey_shadow") == "journey_lunar")
        assert(not state.bridge:TakeCandidate(proposal.id, "journey_shadow"))
    end)
end
