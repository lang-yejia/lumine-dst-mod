local Rules = require("paimon/advisor_rules")
local Camp = require("paimon/advisor_camp")
local Progress = require("lumine_progression")
local Crafting = require("paimon/advisor_crafting")
local Journey = require("paimon/advisor_journey")
local JourneyFacts = require("paimon/advisor_journey_facts")
local GuideIndex = require("journey/expedition_index")
local LUNAR, SHADOW = "journey_lunar", "journey_shadow"

local function WithAdvisor(run)
    local keys = {"Class", "EQUIPSLOTS", "STRINGS", "TheWorld", "TheShard", "TheSim", "GetTime",
        "GetValidRecipe", "RoundBiasedUp", "CanPrototypeRecipe", "WORLD_TILES", "TILE_SCALE"}
    local saved = {}
    for _, key in ipairs(keys) do saved[key] = _G[key] end
    local guide = package.loaded["paimon/guide"]
    local component = package.loaded["components/lumineadvisor"]
    local world_component = package.loaded["components/lumineadvisorworld"]
    Class = function(init)
        local class = {}
        class.__index = class
        return setmetatable(class, {__call = function(_, ...)
            local object = setmetatable({}, class)
            init(object, ...)
            return object
        end})
    end
    EQUIPSLOTS, STRINGS = {}, {NAMES = {}}
    local now, shard, entities = 0, "1", {}
    GetTime = function() return now end
    TheShard = {GetShardId = function() return shard end}
    TheSim = {FindEntities = function() return entities end}
    TheWorld = {components = {}, state = {cycles = 0, phase = "day"}, HasTag = function() return false end}
    package.loaded["paimon/guide"] = {AdvisorLocation = function() end}
    GetValidRecipe = function() end
    package.loaded["components/lumineadvisor"] = nil
    package.loaded["components/lumineadvisorworld"] = nil
    local ok, err = pcall(function()
        local World = require("components/lumineadvisorworld")
        TheWorld.components.lumineadvisorworld = World()
        run(require("components/lumineadvisor"), entities, function(t, s) now, shard = t, s or shard end, World)
    end)
    for _, key in ipairs(keys) do _G[key] = saved[key] end
    package.loaded["paimon/guide"] = guide
    package.loaded["components/lumineadvisor"] = component
    package.loaded["components/lumineadvisorworld"] = world_component
    assert(ok, err)
end

local next_id = 0
local function Entity(prefab, x, components, tags)
    next_id = next_id + 1
    local e = {GUID = next_id, prefab = prefab, x = x, components = components or {}, tags = tags or {}}
    function e:IsValid() return not self.removed end
    function e:HasTag(tag) return self.tags[tag] == true end
    function e:GetDistanceSqToInst(other) return (self.x - other.x)^2 end
    e.Transform = {GetWorldPosition = function() return e.x, 0, 0 end}
    return e
end

local function JourneyOwner(bag)
    local callbacks = {}
    local owner = Entity("lumine", 0, {
        inventory = {FindItem = function() end, Has = function(_, id, amount)
            local count = bag[id] or 0
            return count >= (amount or 1), count
        end},
        luminejourney = {experienced = {}, done = {}},
    })
    owner.userid = "KU_solo"
    function owner:ListenForEvent(event, fn, source) if not source then callbacks[event] = fn end end
    function owner:RemoveEventCallback() end
    function owner:DoPeriodicTask() end
    function owner:IsInLight() return false end
    return owner, callbacks
end

local function AdvisorRPC(owner, advisor, advance)
    local old_json, old_advisor = package.loaded.json, package.loaded["paimon/advisor"]
    package.loaded.json = {encode = function(value) return value end}
    package.loaded["paimon/advisor"] = nil
    local ok, module = pcall(require, "paimon/advisor")
    package.loaded.json, package.loaded["paimon/advisor"] = old_json, old_advisor
    assert(ok, module)
    owner.tags.lumine = true
    owner.components.lumineadvisor = advisor
    function owner:HasAnyTag(...) return false end
    local receive, reply, now
    now = 0
    module.Install(_G, {
        GetClientModRPC = function() end,
        AddPlayerPostInit = function() end,
        AddClientModRPCHandler = function() end,
        AddModRPCHandler = function(_, _, handler) receive = handler end,
        SendModRPCToClient = function(_, _, _, kind, body)
            if kind == "answer" then reply = body end
        end,
    }, {bridge_enabled = false})
    advisor.publish = function() end
    local session = advisor:StartSession()
    return function(action, argument)
        now = now + 1
        advance(now)
        reply = nil
        receive(owner, action, session, argument)
        return reply
    end
end

return function(test)
    require("bridge_test")(test)
    test("question RPC keeps named and follow-up directions on their own route", function()
        WithAdvisor(function(Advisor, _, advance)
            local owner = JourneyOwner({})
            local advisor = Advisor(owner)
            local rpc = AdvisorRPC(owner, advisor, advance)
            advisor.goal = SHADOW
            for _, case in ipairs({
                {"月亮主线走哪条路去月岛", SHADOW, LUNAR, false},
                {"月亮主线有两条路线去月岛，怎么走", SHADOW, LUNAR, false},
                {"去隐士岛走哪条路", SHADOW, LUNAR, false},
                {"瓦器人先走哪条路线到隐士岛", SHADOW, LUNAR, false},
                {"暗影女王要从哪条路进去", LUNAR, SHADOW, false},
                {"先走哪条路线能到远古祭坛", SHADOW, "ruins", false},
                {"那接下来怎么走", SHADOW, SHADOW, false},
                {"先推月亮还是暗影", SHADOW, SHADOW, true},
                {"我手里的材料能推进哪条线", LUNAR, LUNAR, true},
                {"今天不下洞，哪条主线能先做", LUNAR, LUNAR, true},
                {"两条主线哪一条先做", SHADOW, SHADOW, true},
            }) do
                rpc("preview", case[2])
                for _, action in ipairs({"ask", "analyze"}) do
                    rpc("preview", case[2])
                    local reply = assert(rpc(action, case[1]))
                    assert(reply.view.id == case[3] and reply.comparison == case[4], case[1])
                    assert(advisor.goal == SHADOW)
                end
            end
        end)
    end)
    test("comparison RPC offers preparation in the current shard until the item is carried", function()
        WithAdvisor(function(Advisor, _, advance)
            TheWorld.state.cycles = 3
            local bag = {}
            local owner, callbacks = JourneyOwner(bag)
            local advisor = Advisor(owner)
            local rpc = AdvisorRPC(owner, advisor, advance)
            for _, case in ipairs({
                {false, SHADOW, LUNAR, "weaver", "shadowheart", "在地表准备暗影中庭", "暗影线需到洞穴核实"},
                {true, LUNAR, SHADOW, "storm", "archive_resonator_item", "在档案馆准备星象探测仪", "月亮线需到地表核实"},
            }) do
                TheWorld.HasTag = function(_, tag) return tag == "cave" and case[1] end
                advisor.checkpoints = {[case[2]] = {status = "active", stage = case[4], day = 2}}
                advisor.journey_cache = nil
                rpc("preview", case[3])
                local first = assert(rpc("analyze", "双线比较，今天先做哪个"))
                assert(first.view.id == case[3] and first.comparison)
                assert(first.text:find("先" .. case[6], 1, true) and first.text:find(case[7], 1, true))
                bag[case[5]] = 1
                callbacks.itemget()
                local next_reply = rpc("ask", "哪一条主线先推进")
                assert(not next_reply.text:find(case[6], 1, true) and next_reply.text:find(case[7], 1, true))
                bag[case[5]] = nil
                callbacks.itemlose()
                assert(rpc("ask", "哪一条主线先推进").text:find(case[6], 1, true))
            end
        end)
    end)
    test("offline comparison uses carried materials and qualifies unverified shards", function()
        WithAdvisor(function(Advisor)
            STRINGS.NAMES.ALTERGUARDIANHATSHARD = "启迪碎片"
            local bag = {alterguardianhatshard = 1}
            local advisor = Advisor(JourneyOwner(bag))
            function advisor:JourneyPlans()
                local facts = {lunar_champion = "journal"}
                return {[LUNAR] = Journey.Plan(LUNAR, facts, false),
                    [SHADOW] = Journey.Plan(SHADOW, facts, false)}, facts
            end
            local rows = advisor:RouteSummary().routes
            assert(rows[1].materials[1].carried == 1 and rows[1].guide_source == "lunar/rift")
            assert(rows[2].state == "remote" and not rows[2].materials)
            assert(Rules.CompareRoutes(rows, SHADOW) ==
                "先推进月亮线：开启月亮裂隙（随身材料齐）。暗影线需到洞穴核实。")
            bag.alterguardianhatshard = 0
            assert(Rules.CompareRoutes(advisor:RouteSummary().routes, SHADOW):find("随身缺启迪碎片 ×1", 1, true))
        end)
    end)
    test("both main goals have command aliases and each graph node has a real guide destination", function()
        assert(Rules.DEFAULT == LUNAR and Rules.Recognize("战争瓦气人") == LUNAR)
        assert(Rules.Recognize("暗影憎恶下一步") == SHADOW and Rules.Recognize("接下来继续", SHADOW) == SHADOW)
        for _, route in ipairs({"lunar", "shadow"}) do
            local ids = {}
            for _, node in ipairs(Journey.GRAPH[route]) do
                assert(not ids[node.id] and Journey.StageTitle(route, node.id) == node.title)
                ids[node.id] = true
                assert(node.open and Rules.GOALS[node.open] or GuideIndex.RouteStep(route, node.guide))
            end
        end
        assert(Journey.GRAPH.lunar[2] == Journey.GRAPH.shadow[1])
        assert(not GuideIndex.RouteStep("unknown", "robot"))
    end)

    test("lunar planner jumps to confirmed arena phases and lets unrelated milestones stay absent", function()
        assert(Journey.Plan(LUNAR, {}, false).node.id == "island")
        assert(Journey.Plan(LUNAR, {lunar_island = "journal"}, false).node.id == "cave_access")
        assert(Journey.Plan(LUNAR, {lunar_storm = "moonstorm"}, false).node.id == "champion")
        assert(Journey.Plan(LUNAR, {lunar_champion = "journal"}, false).node.id == "rift")
        assert(Journey.Plan(LUNAR, {lunar_rift = "rift_enabled"}, false).node.id == "mutations")
        assert(Journey.Plan(LUNAR, {lunar_mutations = "mutation_tracker"}, false).node.id == "sparkark")
        local advanced = {lunar_project = "arena", lunar_moving = "arena"}
        assert(Journey.Plan(LUNAR, advanced, false).node.id == "moving")
        advanced.lunar_floor = "arena"
        assert(Journey.Plan(LUNAR, advanced, false).node.id == "floor")
        advanced.lunar_construct, advanced.lunar_revenant = "arena", "arena"
        assert(Journey.Plan(LUNAR, advanced, false).node.id == "revenant")
        advanced.lunar_lever = "arena"
        assert(Journey.Plan(LUNAR, advanced, false).node.id == "robot")
    end)

    test("only a dead tracked arena robot is recorded and removal or cooldown is insufficient", function()
        WithAdvisor(function(_, _, _, World)
            local callbacks = {}
            function TheWorld:ListenForEvent(event, fn) callbacks[event] = fn end
            local advisor = World(TheWorld)
            TheWorld.components.lumineadvisorworld = advisor
            local dead, stage = false, "BOSS"
            local boss = Entity("wagboss_robot", 0, {health = {IsDead = function() return dead end}})
            local arena = {GetStateString = function() return stage end, wagboss = boss}
            TheWorld.components.wagpunk_arena_manager = arena
            callbacks.entity_death(TheWorld, {inst = boss})
            assert(not advisor.journey.lunar_robot)
            dead = true
            stage = "LEVER"
            callbacks.entity_death(TheWorld, {inst = boss})
            assert(not advisor.journey.lunar_robot)
            stage = "BOSS"
            local other = Entity("wagboss_robot", 0, boss.components)
            callbacks.entity_death(TheWorld, {inst = other})
            assert(not advisor.journey.lunar_robot)
            callbacks.entity_death(TheWorld, {inst = boss})
            local revision = advisor.journey_revision
            callbacks.entity_death(TheWorld, {inst = boss})
            assert(advisor.journey_revision == revision and advisor.journey.lunar_robot)
            local facts = JourneyFacts.ReadWorld(TheWorld, JourneyOwner({}), false)
            assert(Journey.Plan(LUNAR, facts, false).status == "aftermath")
            boss.removed, stage = true, "BOSSCOOLDOWN"
            facts = JourneyFacts.ReadWorld(TheWorld, JourneyOwner({}), false)
            assert(not facts.lunar_complete and Journey.Plan(LUNAR, facts, false).status == "robot_defeated")
            assert(not callbacks.ms_wagboss_alter_defeated and not callbacks.ms_wagboss_robot_turnoff)
        end)
    end)

    test("native scion first victory upgrades the world result even in a pre-mod save", function()
        WithAdvisor(function()
            local owner = JourneyOwner({})
            TheWorld.components.wagboss_tracker = {IsWagbossDefeated = function() return true end}
            local facts = JourneyFacts.ReadWorld(TheWorld, owner, false)
            assert(facts.lunar_robot and facts.lunar_complete == "wagboss_tracker")
            assert(Journey.Plan(LUNAR, facts, false).status == "complete")
            assert(not facts.shadow_complete)
        end)
    end)

    test("an untracked shrouden death and reward items cannot complete the shadow route", function()
        WithAdvisor(function(_, _, _, World)
            local callbacks = {}
            function TheWorld:ListenForEvent(event, fn) callbacks[event] = fn end
            local world_advisor = World(TheWorld)
            TheWorld.components.lumineadvisorworld = world_advisor
            local player = JourneyOwner({king_cane = 1, queen_torch = 1})
            local boss = Entity("shrouden", 0, {health = {IsDead = function() return true end}})
            function boss:IsInArena() return true end
            callbacks.entity_death(TheWorld, {inst = boss})
            local facts = JourneyFacts.ReadWorld(TheWorld, player, true)
            JourneyFacts.Inventory(facts, player)
            assert(not facts.shadow_complete and not facts.shadow_eye)
            assert(Journey.Plan(SHADOW, facts, true).node.id == "gate")
            assert(not world_advisor:OnSave().journey)
        end)
    end)

    test("tracked shadow boss and eye are live stages; only native completion survives arena removal", function()
        WithAdvisor(function(_, _, _, World)
            local callbacks = {}
            function TheWorld:ListenForEvent(event, fn) callbacks[event] = fn end
            local world_advisor = World(TheWorld)
            TheWorld.components.lumineadvisorworld = world_advisor
            local owner = JourneyOwner({})
            local dead = false
            local boss = Entity("shrouden", 0, {health = {IsDead = function() return dead end}})
            function boss:IsInArena() return true end
            local trial = Entity("charlie_boss_trial", 0, {entitytracker = {GetEntity = function() return boss end}})
            local remove
            function trial:ListenForEvent(_, fn) remove = fn end
            world_advisor:RegisterJourneySite(trial)
            local function Plan()
                return Journey.Plan(SHADOW, JourneyFacts.ReadWorld(TheWorld, owner, true), true)
            end
            assert(Plan().node.id == "abomination")
            dead = true
            assert(Plan().node.id == "eye")
            remove()
            assert(Plan().node.id == "gate")
            assert(not world_advisor.journey.shadow_complete)
            callbacks.ms_defeated_shrouden()
            assert(Plan().status == "complete")
            local saved = world_advisor:OnSave()
            local restored = World(TheWorld)
            restored:OnLoad(saved)
            TheWorld.components.lumineadvisorworld = restored
            assert(Plan().source == "shadow_final_event")
        end)
    end)

    test("shadow falls back to the old native shard flag when an event happened before mod install", function()
        WithAdvisor(function()
            local owner = JourneyOwner({})
            TheWorld.shard = {components = {shard_charlieinfo = {IsCharlieDefeated = function() return true end}}}
            local facts = JourneyFacts.ReadWorld(TheWorld, owner, false)
            assert(Journey.Plan(SHADOW, facts, false).status == "complete")
            assert(Journey.Plan(LUNAR, facts, false).status == "active")
        end)
    end)

    test("shadow ritual picks real missing steps and counts already placed offerings once", function()
        WithAdvisor(function()
            local owner = JourneyOwner({atrium_ritual_organ_bat = 1, atrium_ritual_organ_rocky = 1})
            local placed = Entity("atrium_ritual_organ_worm", 20)
            local key, repaired = false, false
            local gate = Entity("atrium_gate", 20, {
                charliecutscene = {IsGateRepaired = function() return repaired end},
                entitytracker = {GetEntity = function(_, id) return id == "ritualmarking1" and {item = placed} end},
            })
            gate.RITUAL_STATES = {ACTIVE = 2}
            function gate:IsVaultKeySocketed() return key end
            function gate:GetRitualState() return 1 end
            function gate:ListenForEvent() end
            TheWorld.components.lumineadvisorworld:RegisterJourneySite(gate)
            local function Plan()
                local facts = JourneyFacts.ReadWorld(TheWorld, owner, true)
                JourneyFacts.Inventory(facts, owner)
                return Journey.Plan(SHADOW, facts, true)
            end
            assert(Plan().node.id == "weaver")
            repaired = true
            assert(Plan().node.id == "vault")
            key = true
            assert(Plan().node.id == "queen")
            placed.removed = true
            assert(Plan().node.id == "organs")
        end)
    end)

    test("cross-shard history enables preparation but cannot certify a rolled-back terminal", function()
        local remote = Journey.Plan(LUNAR, {}, true, {status = "complete", day = 70})
        assert(remote.status == "remote" and remote.previous.day == 70)
        local after = Journey.Plan(LUNAR, {}, false, remote.previous)
        assert(after.node.id == "island" and after.status == "active")
        assert(Journey.Plan(LUNAR, {}, true, {stage = "storm"}).node.id == "detector_cave")
        assert(Journey.Plan(LUNAR, {detector_carried = "inventory"}, true, {stage = "storm"}).node.id == "return_surface")
        assert(Journey.Plan(SHADOW, {}, false, {stage = "weaver"}).node.id == "shadowheart_surface")
    end)

    test("opportunities honor pause, mute, combat, death and dismissals", function()
        local plan = Journey.Plan(SHADOW, {}, false)
        local prefs = {has_light = false, has_food = false}
        assert(Journey.Opportunity(SHADOW, plan, {}, prefs, {}).id == "light")
        assert(Journey.Opportunity(SHADOW, plan, {}, prefs, {light = true}).id == "food")
        for _, key in ipairs({"paused", "quiet", "combat", "ghost"}) do
            prefs[key] = true
            assert(not Journey.Opportunity(SHADOW, plan, {}, prefs, {}))
            prefs[key] = nil
        end
        prefs.has_light, prefs.has_food = true, true
        assert(Journey.Opportunity(SHADOW, plan, {upgrade_ready = "builder"}, prefs, {}).goal == "upgrade")
        assert(Journey.Opportunity(SHADOW, plan, {deerclops_evidence = "inventory"}, prefs, {}).goal == "deerclops_record")
    end)

    test("view previews preserve focus and checkpoints revalidate after load or shard change", function()
        WithAdvisor(function(Advisor, _, Advance, World)
            local owner = JourneyOwner({})
            local advisor = Advisor(owner)
            assert(advisor:View().id == LUNAR and not advisor.goal)
            assert(advisor:Track(LUNAR))
            advisor:SetContext(SHADOW)
            assert(advisor:View(SHADOW).goal == LUNAR)
            advisor.pause, advisor.dismissed.light = true, true
            TheWorld.components.wagboss_tracker = {IsWagbossDefeated = function() return true end}
            Advance(4)
            assert(advisor:View(LUNAR).recorded)
            local save = advisor:OnSave()
            local restored = Advisor(owner)
            restored:OnLoad(save)
            assert(restored.goal == LUNAR and restored.pause and restored.dismissed.light and not restored.session)
            TheWorld.components.wagboss_tracker = nil
            TheWorld.components.lumineadvisorworld = World()
            TheWorld.HasTag = function() return true end
            Advance(5, "2")
            local away = restored:View(LUNAR)
            assert(not away.recorded and away.journey.previous.status == "complete")
            TheWorld.HasTag = function() return false end
            Advance(9, "1")
            assert(restored:View(LUNAR).journey.title == "踏上月岛")
            assert(restored.checkpoints[LUNAR].status == "active")
            assert(restored:Track(SHADOW) and not restored.pause)
        end)
    end)

    test("route materials distinguish camp, carried and self-reported inventory", function()
        WithAdvisor(function(Advisor, entities, Advance)
            local bag = {}
            local owner, callbacks = JourneyOwner(bag)
            owner.components.areaaware = {CurrentlyInTag = function(_, tag) return tag == "Atrium" end}
            local advisor = Advisor(owner)
            local world = TheWorld.components.lumineadvisorworld
            TheWorld.HasTag = function() return true end
            local gate = Entity("atrium_gate", 20, {entitytracker = {GetEntity = function() end},
                pickable = {caninteractwith = false}, trader = {enabled = true}})
            function gate:IsWaitingForStalker() return false end
            gate.RITUAL_STATES = {ACTIVE = 2}
            function gate:IsVaultKeySocketed() return false end
            function gate:GetRitualState() return 0 end
            function gate:ListenForEvent() end
            world:RegisterJourneySite(gate)
            advisor:SetContext(SHADOW)
            local camp = Entity("lumine_advisor_camp", 0)
            world:SetCamp(camp, owner.userid)
            advisor.camp_shard = "1"
            local key = Entity("atrium_key", 3, {inventoryitem = {}}, {_inventoryitem = true})
            entities[1] = key
            local view, target = advisor:View(SHADOW)
            assert(view.facts.ingredients[1].camp == 1 and view.step == "retrieve_camp" and target == key)
            assert(advisor:SetDeclaration(SHADOW, "shadowheart", 1))
            view = advisor:View(SHADOW)
            assert(view.facts.ingredients[3].declared == 1 and view.facts.ingredients[3].verified == 0)
            assert(view.journey.title == "准备并击败远古织影者")
            bag.shadowheart, bag.atrium_key = 1, 1
            entities[1] = nil
            callbacks.itemget()
            Advance(4)
            assert(not advisor:View(SHADOW).facts.ingredients[3].declared)
            assert(not advisor:View(SHADOW).point)
        end)
    end)

    test("arena expansion uses actual remaining native tile spots and respects the floor dirty event", function()
        WithAdvisor(function(Advisor, _, _, World)
            local callbacks = {}
            function TheWorld:ListenForEvent(event, fn) callbacks[event] = fn end
            TheWorld.components.lumineadvisorworld = World(TheWorld)
            TILE_SCALE, WORLD_TILES = 4, {WAGSTAFF_FLOOR = 7}
            local floor = {[104] = 7}
            TheWorld.Map = {GetTileAtPoint = function(_, x) return floor[x] end}
            TheWorld.components.wagpunk_arena_manager = {
                GetStateString = function() return "TURF" end, storedx_pearl = 100, storedz_pearl = 200,
                TILESPOTS = {{0, 0}, {1, 0}, {2, 0}},
            }
            local advisor = Advisor(JourneyOwner({}))
            local view = advisor:View(LUNAR)
            assert(view.facts.ingredients[1].id == "wagpunk_floor_kit" and view.facts.ingredients[1].required == 2)
            floor[108] = 7
            callbacks.ms_wagpunk_floor_kit_deployed()
            assert(advisor:View(LUNAR).facts.ingredients[1].required == 1)
        end)
    end)

    test("solo RPC rejects stale and mismatched suggestions, and only explicit tracking switches the goal", function()
        WithAdvisor(function(Advisor, _, Advance)
            local previous_json = package.loaded.json
            local previous_rpc = package.loaded["paimon/advisor"]
            local outgoing, opened, serial = {}, nil, 0
            package.loaded.json = {encode = function(value)
                -- The test transport represents the wire revision separately from the message.
                local route = value.journey
                local signature = table.concat({value.id or "", value.goal or "", tostring(value.paused),
                    route and route.title or "", route and route.opportunity and route.opportunity.id or "",
                    route and tostring(route.quiet) or ""}, "|")
                outgoing[signature] = value
                return signature
            end}
            package.loaded["paimon/advisor"] = nil
            local ok, err = pcall(function()
                local postinit, interact, guide
                local hooks = {
                    GetClientModRPC = function(_, rpc) return rpc end,
                    AddPlayerPostInit = function(fn) postinit = fn end,
                    AddModRPCHandler = function(_, _, fn) interact = fn end,
                    AddClientModRPCHandler = function() end,
                    SendModRPCToClient = function(rpc, _, session, kind, data)
                        if rpc == "update" then
                            serial = serial + 1
                            opened = {session = session, kind = kind, view = outgoing[data]}
                        end
                    end,
                }
                TheWorld.ismastersim = true
                require("paimon/advisor").Install({TheWorld = TheWorld, GetTime = GetTime}, hooks, {
                    open_guide = function(_, id, kind) guide = kind .. "/" .. id end,
                })
                local owner = JourneyOwner({})
                owner.tags.lumine = true
                function owner:HasAnyTag(...) return false end
                function owner:AddComponent(id) self.components[id] = Advisor(self) end
                owner._paimon = Entity("lumine_paimon", 0)
                owner._paimon.owner = owner
                function owner._paimon:HasAnyTag(...) return false end
                postinit(owner)
                local state = owner.components.lumineadvisor
                interact(owner, "open", "")
                assert(opened.kind == "open" and opened.view.id == LUNAR)
                local old_revision = opened.view.revision
                Advance(1)
                interact(owner, "preview", opened.session, SHADOW)
                assert(opened.view.journey.opportunity.id == "light" and not state.goal)
                Advance(2)
                interact(owner, "dismiss", opened.session, "light", 0, old_revision)
                assert(not state.dismissed.light and opened.view.journey.opportunity.id == "light")
                Advance(3)
                interact(owner, "track", opened.session, SHADOW, 0, opened.view.revision)
                assert(state.goal == SHADOW)
                Advance(4)
                interact(owner, "opportunity", "wrong_session", "light", 0, opened.view.revision)
                assert(state.context == SHADOW)
                interact(owner, "opportunity", opened.session, "light", 0, opened.view.revision)
                assert(state.context == "caves" and state.goal == SHADOW)
                Advance(5)
                interact(owner, "preview", opened.session, LUNAR)
                Advance(6)
                interact(owner, "guide", opened.session)
                assert(guide == "lunar/find_island" and state.goal == SHADOW)
                Advance(7)
                interact(owner, "pause", opened.session, "on")
                Advance(8)
                interact(owner, "pause", opened.session, "on")
                assert(state.pause and not opened.view.journey.opportunity)
                Advance(9)
                interact(owner, "pause", opened.session, "off")
                Advance(10)
                interact(owner, "dismiss", opened.session, "light", 0, opened.view.revision)
                assert(state.dismissed.light and opened.view.journey.opportunity.id == "food")
                Advance(11)
                interact(owner, "quiet", opened.session, "on")
                assert(state.quiet and not opened.view.journey.opportunity and serial > 5)
            end)
            package.loaded.json = previous_json
            package.loaded["paimon/advisor"] = previous_rpc
            assert(ok, err)
        end)
    end)

    test("recipe checks distinguish technology, a held ingredient and a missing ingredient", function()
        local part = {id = "goldenaxe", usable = 0, required = 1, held = 1}
        local facts = {recipe = "lumine_travel_multitool", available = true, eligible = true,
            known = false, prototype = false, ingredients = {part}}
        assert(Crafting.Plan(facts).step == "equipped")
        part.held = 0
        assert(Crafting.Plan(facts).step == "materials")
        part.usable, facts.has_materials = 1, true
        assert(Crafting.Plan(facts).step == "technology")
        facts.prototype = true
        assert(Crafting.Plan(facts).step == "ready")
        facts.known, facts.prototype = true, false
        assert(Crafting.Plan(facts).step == "ready")
    end)

    test("owning and crafting the refined tool have different progress", function()
        assert(Rules.Plan("upgrade", {facts = {owned = true}}) == "owned")
        assert(Rules.Plan("upgrade", {facts = {}, complete = true}) == "complete")
    end)

    test("crafting plan divides a shortfall into equipped, closed camp, and remaining quantities", function()
        local part = {id = "goldenaxe", required = 4, carried = 0, usable = 1, held = 1, camp = 2, camp_fetch = 1}
        local facts = {recipe = "lumine_travel_multitool", available = true, eligible = true, ingredients = {part}}
        local plan = Crafting.Plan(facts)
        assert(plan.step == "equipped" and plan.amount == 1 and plan.need.remaining == 1 and plan.need.fetch == 1)
        part.held, part.usable = 0, 2
        plan = Crafting.Plan(facts)
        assert(plan.step == "retrieve_camp" and plan.amount == 1 and plan.need.remaining == 1 and plan.need.unequip == 0)
        part.camp_fetch = 0
        plan = Crafting.Plan(facts)
        assert(plan.step == "materials" and plan.amount == 2 and plan.need.camp_known)
        part.camp_fetch = nil
        assert(not Crafting.Plan(facts).need.camp_known)
    end)

    test("goal terms and followup match stable ids", function()
        assert(Rules.Recognize("巨鹿眼球怎么收录") == "deerclops_record")
        assert(Rules.Recognize("龙蝇鳞片在哪里") == "dragonfly_record")
        assert(Rules.Recognize("那下一步呢？", "deerclops_record") == "deerclops_record")
        assert(Rules.Recognize("想升级多用折叠工具") == "upgrade")
        assert(Rules.Recognize("没有火把怎么办") == "first_night")
        assert(Rules.Recognize("那还缺什么？", "caves") == "caves")
        assert(Rules.Recognize("我喜欢做饭") == nil)
    end)

    test("each boss goal points to real evidence and both handbook entries", function()
        local catalog = require("journey/catalog")
        local guides = require("journey/boss_guides")
        for _, id in ipairs(Rules.ORDER) do
            local goal = assert(Rules.GOALS[id])
            assert(goal.tab and #goal.tab > 0)
            if goal.boss then
                assert(Rules.BOSSES[goal.boss] == goal)
                assert(goal.evidence == Progress.EVIDENCE[goal.boss])
                assert(catalog.Find(goal.guide) and guides.by_id[goal.guide])
            end
        end
        assert(Rules.GOALS.deerclops_record.evidence == "deerclops_eyeball")
        assert(Rules.GOALS.dragonfly_record.evidence == "dragon_scales")
    end)

    test("darkness is urgent but ordinary hunger yields to combat", function()
        assert(Rules.Survival({phase = "dusk", low_hunger = true, combat = true}) == "darkness")
        assert(Rules.Survival({phase = "night", near_light = true, low_hunger = true}) == "hunger")
        assert(Rules.Survival({phase = "night", has_light = true, low_hunger = true, combat = true}) == "darkness")
        assert(Rules.Survival({phase = "dusk", has_light = true, low_hunger = true, combat = true}) == nil)
        assert(Rules.Survival({phase = "night", in_caves = true, combat = true}) == nil)
        assert(Rules.Survival({phase = "night", first_night_done = true}) == nil)
        assert(Rules.Survival({phase = "night", ghost = true}) == nil)
    end)

    test("caves and ruins use actual light, food and site progress", function()
        assert(Rules.Step("caves", {}) == "light")
        assert(Rules.Step("caves", {has_light = true}) == "supplies")
        local state = {has_light = true, has_food = true, in_caves = true}
        assert(Rules.Step("ruins", state) == "find_ruins")
        state.has_landmark = true
        assert(Rules.Step("ruins", state) == "reach_ruins")
    end)

    test("daytime preparation and keeping light through the night are distinct", function()
        assert(Rules.Step("first_night", {phase = "day"}) == "light")
        assert(Rules.Step("first_night", {phase = "dusk", has_light = true}) == "ready_for_night")
        assert(Rules.Step("first_night", {phase = "night", near_light = true}) == "wait_for_dawn")
    end)

    test("camp index counts a boundary stack and excludes remote, locked and carried items", function()
        WithAdvisor(function(_, entities)
            local owner = Entity("lumine", 0, {inventory = {opencontainers = {}}})
            local marker = Entity(Camp.PREFAB, 0)
            local function Scale(x, holder, num)
                return Entity("dragon_scales", x, {inventoryitem = {owner = holder},
                    stackable = {StackSize = function() return num end}})
            end
            local teammate = Entity("wilson", 0)
            local chest = Entity("icebox", 10)
            local stored = Scale(10, chest, 2)
            chest.components.container = {
                canbeopened = true, GetNumSlots = function() return 1 end,
                GetItemInSlot = function() return stored end,
                IsRestricted = function() return false end,
                Has = function() return true end,
            }
            local locked = Entity("treasurechest", 0, {container = {
                canbeopened = false, GetNumSlots = function() error("locked") end,
            }})
            local ground = Scale(16, nil, 3)
            local other = Scale(0, teammate, 99)
            local outside = Scale(16.01, nil, 10)
            for _, item in ipairs({chest, stored, ground, other, outside, locked}) do
                entities[#entities + 1] = item
            end
            local stock, sources, watched, craft = Camp.Read(owner, marker, {dragon_scales = true})
            assert(stock.dragon_scales == 5 and sources.dragon_scales == chest)
            assert(watched[chest] and watched[stored] and watched[ground] and not watched[other])
            owner.components.inventory.opencontainers[chest] = true
            local amount, source = Camp.CraftStock(owner, craft.dragon_scales)
            assert(amount == 3 and source == ground)
            assert(Camp.Contains(owner, marker, chest, "dragon_scales"))
            chest.components.container.canbeopened = false
            assert(not Camp.Contains(owner, marker, chest, "dragon_scales"))
        end)
    end)

    test("dragonfly follows confirmed locations, self-reports and the real recording lifecycle", function()
        WithAdvisor(function(Advisor, entities, Advance, World)
            local bag = 0
            local record = {}
            local owner = Entity("lumine", 0, {
                inventory = {
                    Has = function() return bag > 0, bag end,
                    FindItem = function() end,
                },
                luminejourney = {done = {}, experienced = {},
                    records = {GuideStatus = function() return record.state end}},
            })
            owner.userid = "KU_test"
            function owner:ListenForEvent() end
            function owner:RemoveEventCallback() end
            function owner:DoPeriodicTask() end
            local marker = Entity(Camp.PREFAB, 0)
            local world = TheWorld.components.lumineadvisorworld
            world:SetCamp(marker, owner.userid)
            world:RecordBoss("dragonfly")
            local world2 = World()
            world2:OnLoad(world:OnSave())
            assert(world2.defeated.dragonfly and not world2.camps[owner.userid])

            local advisor = Advisor(owner)
            advisor.camp_shard = "1"
            local id = "dragonfly_record"
            advisor:SetContext(id)
            local view = advisor:View(id)
            assert(view.step == "challenge_boss" and view.defeated)
            assert(advisor:SetDeclaration(id, "dragon_scales", 1))
            assert(advisor:View(id).step == "challenge_boss")
            assert(advisor:Track(id))
            owner.components.luminejourney.experienced.dragonfly = true
            assert(advisor:View(id).step == "retrieve_declared")
            assert(not advisor:SetDeclaration(id, "wrong_item", 1))
            assert(not advisor:SetDeclaration(id, "dragon_scales", 1.5))
            assert(advisor:SetDeclaration(id, "dragon_scales", 0))
            assert(advisor:View(id).step == "find_evidence")

            local scale = Entity("dragon_scales", 1, {inventoryitem = {}})
            entities[1] = scale
            Advance(4)
            local target
            view, target = advisor:View(id)
            assert(view.step == "retrieve_camp" and target == scale)
            local cleared = false
            advisor.send_marker = function(x) if x == nil then cleared = true end end
            assert(advisor:Point(view, target))
            scale.x = Camp.RADIUS + 1
            advisor:InvalidateCamp()
            advisor:Tick()
            assert(cleared and not advisor.mark and advisor:View(id).step == "find_evidence")

            assert(advisor:SetDeclaration(id, "dragon_scales", 1))
            local restored = Advisor(owner)
            restored:OnLoad(advisor:OnSave())
            Advance(8, "2")
            local other = restored:View(id)
            local material = other.facts.ingredients[1]
            assert(other.step == "retrieve_declared" and material.camp == nil and material.declared == 1)
            assert(material.last_seen == 0 and other.camp == "other_shard")
            bag = 1
            view = restored:View(id)
            assert(view.step == "submit_evidence" and view.facts.ingredients[1].declared == nil)
            bag, record.state = 0, "recording"
            assert(restored:View(id).step == "recording")
            owner.components.luminejourney.done.dragonfly = true
            assert(restored:View(id).step == "complete" and restored.goal == nil)
        end)
    end)

    test("deerclops uses its own combat, evidence and recording; completing it leaves dragonfly intact", function()
        WithAdvisor(function(Advisor, entities, _, World)
            local bag, active = {}, nil
            local journey = {done = {}, experienced = {}, records = {GuideStatus = function(_, id)
                if active then return active == id and "recording" or "other_recording" end
            end}}
            local owner = Entity("lumine", 0, {luminejourney = journey, inventory = {
                Has = function(_, prefab) return (bag[prefab] or 0) > 0, bag[prefab] or 0 end,
            }})
            owner.userid = "KU_solo"
            function owner:ListenForEvent() end
            function owner:RemoveEventCallback() end
            function owner:DoPeriodicTask() end

            local world = TheWorld.components.lumineadvisorworld
            world:OnLoad({dragonfly = true})
            assert(world.defeated.dragonfly and not world.defeated.deerclops)
            world:RecordBoss("mutateddeerclops")
            assert(not world.defeated.mutateddeerclops)
            world:RecordBoss("deerclops")
            local restored = World()
            restored:OnLoad(world:OnSave())
            assert(restored.defeated.dragonfly and restored.defeated.deerclops)
            local marker = Entity(Camp.PREFAB, 0)
            world:SetCamp(marker, owner.userid)
            entities[1] = Entity("deerclops_eyeball", 1, {inventoryitem = {}})

            local advisor = Advisor(owner)
            advisor.camp_shard = "1"
            advisor:OnLoad({version = 2, goal = "dragonfly_record", camp_shard = "1"})
            assert(advisor.goal == "dragonfly_record")
            assert(advisor:View().id == "dragonfly_record")
            advisor:SetContext("deerclops_record")
            local view = advisor:View("deerclops_record")
            assert(view.boss == "deerclops" and view.defeated and not view.participated)
            assert(view.step == "challenge_boss" and view.guide == "deerclops")
            assert(advisor:Track("deerclops_record"))

            journey.experienced.deerclops = true
            local target
            view, target = advisor:View()
            assert(view.step == "retrieve_camp" and target == entities[1] and view.hint_item == "deerclops_eyeball")
            local dragonfly = advisor:View("dragonfly_record")
            assert(dragonfly.facts.ingredients[1].camp == 0 and dragonfly.step == "challenge_boss")
            bag.deerclops_eyeball = 1
            active = "dragonfly"
            assert(advisor:View().step == "other_recording")
            active = nil
            assert(advisor:View().step == "submit_evidence")
            active = "deerclops"
            bag.deerclops_eyeball = 0
            assert(advisor:View().step == "recording")

            advisor:StartSession()
            advisor:SetContext("dragonfly_record")
            local pushed
            advisor.publish = function(_, next_view) pushed = next_view end
            journey.done.deerclops = true
            advisor:Tick()
            assert(pushed.id == "dragonfly_record" and not pushed.recorded and not advisor.goal)
            assert(advisor:View("deerclops_record").step == "complete")
        end)
    end)

    test("upgrade shares the material planner without treating a declaration as craftable", function()
        local part = {id = "carpentry_blade_moonglass", carried = 0, held = 0, usable = 0, required = 3}
        local state = {facts = {recipe = "lumine_travel_multitool_refined", available = true,
            eligible = true, known = true, has_materials = false,
            ingredients = {part}}}
        Rules.Material(part, 1, 2)
        assert(part.planned == 2 and Rules.Plan("upgrade", state) == "materials")
        Rules.Material(part, 0, 3)
        assert(Rules.Plan("upgrade", state) == "retrieve_declared")
        Rules.Material(part, 3, nil)
        part.camp_fetch = 3
        local step, id = Rules.Plan("upgrade", state)
        assert(step == "retrieve_camp" and id == part.id)
        state.facts.has_materials = true
        assert(Rules.Plan("upgrade", state) == "ready")
    end)

    test("cyclic recipes stop expanding and report the unmet item", function()
        local root = {recipe = "a", available = true, eligible = true,
            ingredients = {{id = "b", held = 0, usable = 0, required = 1}}}
        local child = {recipe = "b", available = true, eligible = true,
            ingredients = {{id = "a", held = 0, usable = 0, required = 1}}}
        local plan = Crafting.Plan(root, {a = root, b = child})
        assert(plan.step == "materials" and plan.item == "a" and table.concat(plan.chain, "/") == "a/b")
    end)

    test("the upgrade follows live recipes through camp, intermediate crafting, workstations and completion", function()
        WithAdvisor(function(Advisor, entities)
            local root, basic = "lumine_travel_multitool_refined", "lumine_travel_multitool"
            local function Recipe(id, level, ...)
                local ingredients = {}
                for _, part in ipairs({...}) do ingredients[#ingredients + 1] = {type = part[1], amount = part[2]} end
                return {name = id, product = id, level = level, ingredients = ingredients}
            end
            local recipes = {
                [root] = Recipe(root, {SCIENCE = 2}, {basic, 1}, {"multitool_axe_pickaxe", 1},
                    {"carpentry_blade_moonglass", 1}, {"nightmarefuel", 1}),
                [basic] = Recipe(basic, {SCIENCE = 2}, {"goldenaxe", 1}, {"goldenpickaxe", 1},
                    {"goldenshovel", 1}, {"marble", 1}, {"pigskin", 1}),
                goldenaxe = Recipe("goldenaxe", {SCIENCE = 2}, {"twigs", 4}, {"goldnugget", 2}),
                goldenpickaxe = Recipe("goldenpickaxe", {SCIENCE = 2}, {"twigs", 4}, {"goldnugget", 2}),
                goldenshovel = Recipe("goldenshovel", {SCIENCE = 2}, {"twigs", 4}, {"goldnugget", 2}),
                multitool_axe_pickaxe = Recipe("multitool_axe_pickaxe", {ANCIENT = 4}, {"goldenaxe", 1},
                    {"goldenpickaxe", 1}, {"thulecite", 2}),
                carpentry_blade_moonglass = Recipe("carpentry_blade_moonglass", {CELESTIAL = 3},
                    {"moonglass", 6}, {"moonbutterfly", 1}),
            }
            GetValidRecipe = function(id) return recipes[id] end
            RoundBiasedUp = function(amount) return math.floor(amount + .5) end
            CanPrototypeRecipe = function(required, accessible)
                for kind, amount in pairs(required) do
                    if (accessible[kind] or 0) < amount then return false end
                end
                return true
            end

            local bag = {twigs = 12, goldnugget = 6, pigskin = 1, thulecite = 2, moonglass = 6,
                moonbutterfly = 1, nightmarefuel = 1}
            local held, callbacks = {}, {}
            EQUIPSLOTS = {HANDS = "hands"}
            local inventory = {
                Has = function(_, id, amount) return (bag[id] or 0) >= amount, bag[id] or 0 end,
                GetEquippedItem = function(_, slot) return held[slot] end,
            }
            local builder = {accessible_tech_trees = {}, ingredientmod = 1,
                CanLearn = function() return true end, KnowsRecipe = function() return false end,
                HasIngredients = function(_, recipe)
                    for _, part in ipairs(recipe.ingredients) do
                        if (bag[part.type] or 0) < part.amount then return false end
                    end
                    return true
                end}
            local owner = Entity("lumine", 0, {inventory = inventory, builder = builder})
            owner.userid = "KU_craft"
            function owner:ListenForEvent(event, fn, source) if not source then callbacks[event] = fn end end
            function owner:RemoveEventCallback() end
            function owner:DoPeriodicTask() end
            local advisor = Advisor(owner)
            advisor.camp_shard = "1"
            advisor:SetContext("upgrade")
            assert(advisor:Track("upgrade"))
            TheWorld.components.lumineadvisorworld:SetCamp(Entity(Camp.PREFAB, 0), owner.userid)
            local marble = Entity("marble", 1, {inventoryitem = {}})
            entities[1] = marble
            local view, target = advisor:View()
            assert(view.step == "retrieve_camp" and view.facts.recipe == basic and target == marble)

            marble.removed = true
            bag.marble = 1
            advisor:InvalidateCamp()
            view = advisor:View()
            assert(view.step == "technology" and view.facts.recipe == "goldenaxe")
            assert(#view.craft.parents == 2 and view.craft.parents[1].recipe == root
                and view.craft.parents[2].recipe == basic and #view.craft.parents[2].ingredients == 5)
            assert(advisor:SetDeclaration("upgrade", "goldenaxe", 1))
            assert(advisor:View().step == "retrieve_declared" and advisor:View().hint_item == "goldenaxe")
            assert(not advisor:SetDeclaration("upgrade", "not_in_the_plan", 1))
            assert(advisor:SetDeclaration("upgrade", "goldenaxe", 0))

            local function Build(id)
                local recipe = recipes[id]
                assert(builder:HasIngredients(recipe) and CanPrototypeRecipe(recipe.level, builder.accessible_tech_trees), id)
                for _, part in ipairs(recipe.ingredients) do bag[part.type] = bag[part.type] - part.amount end
                bag[id] = (bag[id] or 0) + 1
                callbacks.builditem(owner, {item = {prefab = id}})
            end
            builder.accessible_tech_trees.SCIENCE = 2
            for _, id in ipairs({"goldenaxe", "goldenpickaxe", "goldenshovel", basic}) do
                view = advisor:View()
                assert(view.step == "ready" and view.facts.recipe == id, id .. " " .. view.step .. " " .. view.facts.recipe)
                Build(id)
                assert(not advisor.completed.upgrade)
            end
            held.hands, bag[basic] = Entity(basic, 0), 0
            assert(advisor:View().step == "equipped" and advisor:View().hint_item == basic)
            held.hands, bag[basic] = nil, 1

            -- The gold tools consumed by the first build cannot satisfy the axe-pickaxe.
            view = advisor:View()
            assert(view.step == "technology" and view.facts.recipe == "carpentry_blade_moonglass"
                and view.facts.station == "完整天体祭坛")
            builder.accessible_tech_trees.CELESTIAL = 3
            Build("carpentry_blade_moonglass")
            assert(advisor:View().step == "materials" and advisor:View().hint_item == "twigs")
            bag.twigs, bag.goldnugget = 8, 4
            Build("goldenaxe")
            Build("goldenpickaxe")
            view = advisor:View()
            assert(view.step == "technology" and view.facts.recipe == "multitool_axe_pickaxe"
                and view.facts.station == "完整远古伪科学站")
            builder.accessible_tech_trees.ANCIENT = 4
            Build("multitool_axe_pickaxe")
            assert(advisor:View().step == "ready" and advisor:View().facts.recipe == root)
            bag[root] = 1
            assert(advisor:View().step == "owned")
            bag[root] = nil
            Build(root)
            assert(advisor:View().step == "complete" and advisor:OnSave().completed.upgrade)
        end)
    end)
end
