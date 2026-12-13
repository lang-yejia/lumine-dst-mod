local F = require("fixtures")
local Elements = require("lumine_statue_elements")
local now

local function Setup()
    F.world()
    now = 100
    GetTime = function() return now end
    STRINGS = {NAMES = {}}
    math.clamp = function(n, lo, hi) return math.min(hi, math.max(lo, n)) end
    local index = require("components/luminestatueindex")({})
    TheWorld.components = {luminestatueindex = index}
    return index
end

local function Player(index, userid)
    local health = {maxhealth = 150, currenthealth = 60, penalty = .2}
    function health:GetMaxWithPenalty() return self.maxhealth * (1 - self.penalty) end
    function health:IsDead() return self.currenthealth == 0 end
    function health:SetVal(v) self.currenthealth = v end
    function health:ForceUpdateHUD() end
    function health:OnSave() return {maxhealth = self.maxhealth} end
    local sanity = {max = 200, current = 100}
    function sanity:GetMaxWithPenalty() return self.max end
    function sanity:SetCurrent(v) self.current = v end
    local hunger = {max = 150, current = 75}
    function hunger:GetPercent() return self.current / self.max end
    function hunger:SetPercent(p) self.current = self.max * p end
    local inventory = {stock = {}, spent = 0}
    for _, id in ipairs(Elements.order) do
        for _, spec in ipairs(Elements[id].offering) do inventory.stock[spec[1]] = 12 end
    end
    function inventory:Has(name, count) return (self.stock[name] or 0) >= count, self.stock[name] or 0 end
    function inventory:ConsumeByName(name, count)
        assert(self.stock[name] >= count)
        self.stock[name], self.spent = self.stock[name] - count, self.spent + count
    end
    local player = {userid = userid, components = {health = health, sanity = sanity, hunger = hunger, inventory = inventory}}
    function player:IsValid() return true end
    function player:HasTag() return self.ghost end
    function player:ListenForEvent() end
    function player:DoTaskInTime() end
    function player:GetDistanceSqToInst() return self.distance or 0 end
    function player:PushEvent(name) self.last_event = name end
    player.components.luminestatuebonus = require("components/luminestatuebonus")(player)
    index:Track(player)
    return player, health, sanity, hunger
end

local function StatueFactory()
    Asset, MakeObstaclePhysics, MakePlacer = function() end, function() end, function() end
    ACTIONS = {HAMMER = {}}
    SpawnPrefab = function() return {Transform = {SetPosition = function() end}, SetUp = function() end} end
    function Prefab(_, fn) return fn end
    function net_tinybyte()
        return {val = 0, value = function(self) return self.val end, set = function(self, v) self.val = v end}
    end
    function CreateEntity()
        local inst = {events = {}, components = {}, entity = {}, AnimState = {}, tasks = {}}
        inst.Transform = {GetWorldPosition = function() return 0, 0, 0 end}
        inst.SoundEmitter = {PlaySound = function() end}
        for _, name in ipairs({"AddTransform", "AddAnimState", "AddSoundEmitter", "AddNetwork", "SetPristine"}) do
            inst.entity[name] = function() end
        end
        function inst.AnimState:SetBank(bank) self.bank = bank end
        function inst.AnimState:SetBuild(build) self.build = build end
        function inst.AnimState:SetLightOverride() end
        function inst.AnimState:PlayAnimation(anim) self.anim = anim end
        function inst.AnimState:IsCurrentAnimation(anim) return self.anim == anim end
        function inst.AnimState:SetMultColour(...) self.tint = {...} end
        function inst:ListenForEvent(name, cb) self.events[name] = cb end
        function inst:SetDeploySmartRadius() end
        function inst:AddTag() end
        function inst:AddComponent(name)
            local component = {}
            for _, method in ipairs({"SetDist", "SetOnPlayerNear", "SetOnPlayerFar",
                "SetWorkAction", "SetWorkLeft", "DropLoot"}) do component[method] = function() end end
            function component:SetOnFinishCallback(cb) self.finish = cb end
            function component:SetWorkable(enabled) self.workable = enabled end
            self.components[name] = component
        end
        function inst:Remove() self.events.onremove(self) end
        local function Schedule(self, delay, callback, period)
            local task = {time = now + delay, callback = callback, period = period}
            function task:Cancel() self.cancelled = true end
            self.tasks[#self.tasks + 1] = task
            return task
        end
        function inst:DoTaskInTime(delay, callback) return Schedule(self, delay, callback) end
        function inst:DoPeriodicTask(period, callback) return Schedule(self, period, callback, period) end
        function inst:Advance(seconds)
            local deadline = now + seconds
            while true do
                local next_task
                for _, task in ipairs(self.tasks) do
                    if not task.cancelled and task.time <= deadline and (not next_task or task.time < next_task.time) then
                        next_task = task
                    end
                end
                if not next_task then break end
                now = next_task.time
                if next_task.period then next_task.time = now + next_task.period else next_task:Cancel() end
                next_task.callback(self)
            end
            now = deadline
        end
        return inst
    end
    return require("prefabs/lumine_seven_statue")
end

local function ConvertAndFinish(statue, id, player)
    if not statue:Convert(id, player) then return false end
    statue:Advance(Elements.ritual_duration + .12)
    return statue.fixed_element == id
end

return function(test)
    test("conversion is single-use and reserved for the builder", function()
        local index = Setup()
        local a = Player(index, "A")
        local b = Player(index, "B")
        local statue = StatueFactory()()
        assert(statue._statue_element:value() == 0)
        statue.events.onbuilt(statue, {builder = a})
        assert(not statue:Convert("wind", b))
        assert(not statue:Convert("invalid", a))
        assert(ConvertAndFinish(statue, "wind", a) and statue:HasOffered("wind"))
        assert(not statue:Convert("wind", a) and not statue:Convert("geo", a))
        assert(statue.fixed_element == "wind" and statue.statue_owner == "A")
        assert(index:Mask("A") == 1 and index:Mask("B") == 0)
    end)

    test("seven bonuses, duplicate destruction, final destruction and rebuilding", function()
        local index = Setup()
        local a, health, sanity, hunger = Player(index, "A")
        local factory, statues = StatueFactory(), {}
        for i, id in ipairs(Elements.order) do
            statues[i] = factory()
            assert(ConvertAndFinish(statues[i], id, a))
            assert(health.maxhealth == 150 + i * 20)
        end
        assert(health.maxhealth == 290 and sanity.max == 270 and hunger.max == 220)
        assert(health:OnSave().maxhealth == 150)
        assert(health.currenthealth == health:GetMaxWithPenalty() / 2 and sanity.current == 135 and hunger.current == 110)
        local duplicate = factory()
        assert(ConvertAndFinish(duplicate, "wind", a) and health.maxhealth == 290)
        duplicate:Remove()
        assert(health.maxhealth == 290)
        statues[1].components.workable.finish(statues[1])
        assert(health.maxhealth == 270)
        local rebuilt = factory()
        assert(ConvertAndFinish(rebuilt, "wind", a) and health.maxhealth == 290)
    end)

    test("save ratios survive native stat clamping and remote contributions are reapplied once", function()
        local index = Setup()
        local old, health = Player(index, "A")
        index:Receive("caves", "A", 127)
        health.currenthealth = 174
        local ratio = old.components.luminestatuebonus:OnSave().ratios.health
        local worldsave = index:OnSave()
        index = Setup()
        index:OnLoad(worldsave)
        local new, restored = Player(index, "A")
        new.components.luminestatuebonus:OnLoad({ratios = {health = ratio, sanity = .5, hunger = .5}})
        index:Refresh("A")
        index:Refresh("A")
        assert(restored.maxhealth == 290 and math.abs(restored.currenthealth - 174) < .001)
    end)

    test("legacy migration keeps known elements and never invents an owner", function()
        local index = Setup()
        local factory = StatueFactory()
        local legacy = factory()
        legacy:OnLoad({last_element = "geo", offered = {wind = true, geo = true}, owner = "A"})
        assert(legacy.fixed_element == "geo" and legacy.statue_owner == nil)
        assert(legacy._statue_element:value() == 2 and index:Mask("A") == 0)
        assert(Elements.LegacyElement({offered = {wind = true, geo = true}}) == nil)
        assert(Elements.LegacyElement({offered = {wind = true}}) == "wind")
        local a = Player(index, "A")
        local statue = factory()
        assert(ConvertAndFinish(statue, "cryo", a))
        local saved = {workable = {workleft = 4}}
        assert(statue:OnSave(saved) == nil, "prefab OnSave must not return entity references")
        assert(saved.element == "cryo" and saved.owner == "A" and saved.fixed_version == 2)
        assert(saved.workable.workleft == 4)
        index = Setup()
        local restored = factory()
        restored:OnLoad(saved)
        local b, health = Player(index, "A")
        index:Refresh(b.userid)
        index:Change(restored, true)
        assert(restored.fixed_element == "cryo" and health.maxhealth == 170)
        assert(restored.AnimState.tint[4] == 1)
    end)

    test("unattuned statue preserves builder ownership without contributing a bonus", function()
        local index = Setup()
        local factory = StatueFactory()
        local original = factory()
        original.events.onbuilt(original, {builder = {userid = "A"}})
        local data = {}
        assert(original:OnSave(data) == nil)
        local restored = factory()
        restored:OnLoad(data)
        assert(restored._statue_element:value() == 0 and restored.statue_owner == "A")
        assert(index:Mask("A") == 0 and not restored:Convert("geo", Player(index, "B")))
        assert(ConvertAndFinish(restored, "geo", Player(index, "A")) and index:Mask("A") == 2)
    end)

    test("remote masks deduplicate, clear, preserve external bonuses and never revive ghosts", function()
        local index = Setup()
        local player, health, sanity, hunger = Player(index, "A")
        local statue = StatueFactory()()
        assert(ConvertAndFinish(statue, "wind", player))
        health.maxhealth = health.maxhealth + 35
        index:Receive("caves", "A", 3)
        assert(health.maxhealth == 225 and sanity.max == 220 and hunger.max == 170)
        index:Receive("caves", "B", 127)
        assert(health.maxhealth == 225)
        health.currenthealth, player.ghost = 0, true
        index:Receive("caves", "A", 0)
        assert(health.maxhealth == 205 and health.currenthealth == 0)
        statue:Remove()
        assert(health.maxhealth == 185 and sanity.max == 200 and hunger.max == 150)
    end)

    test("wire IDs, unique independent builds and recipe essence mapping", function()
        local builds = {}
        local factory = StatueFactory()
        local index = Setup()
        local a = Player(index, "A")
        for i, id in ipairs(Elements.order) do
            local element = Elements[id]
            local statue = factory()
            assert(element.wire == i and Elements.by_item[element.item] == id)
            assert(element.offering[1][1] == element.item and element.offering[1][2] == 1)
            assert(ConvertAndFinish(statue, id, a) and statue._statue_element:value() == i)
            local build = statue.AnimState.build
            assert(build == element.build and not builds[build] and statue.AnimState.tint[4] == 1)
            builds[build] = true
        end
        assert(Elements.Count(index:Mask("A")) == 7)
    end)

    test("missing materials spend nothing and the model fades through one reveal before credit", function()
        local index = Setup()
        local a = Player(index, "A")
        local statue = StatueFactory()()
        local bag = a.components.inventory
        bag.stock.kelp = 1
        assert(not statue:Convert("hydro", a) and bag.spent == 0)
        bag.stock.kelp = 2
        a.distance = 100
        assert(not statue:Convert("hydro", a) and bag.spent == 0)
        a.distance = 0
        assert(statue:Convert("hydro", a) and bag.spent == 3)
        assert(not statue:Convert("hydro", a) and bag.spent == 3 and not statue.components.workable.workable)
        assert(statue._statue_ritual_target:value() == Elements.hydro.wire and not statue:HasOffered("hydro"))
        statue:Advance(1.23)
        assert(statue.AnimState.build == "lumine_seven_statue" and statue.AnimState.tint[4] < .4 and index:Mask("A") == 0)
        statue:Advance(.38)
        assert(statue.AnimState.build == Elements.hydro.build and statue.AnimState.tint[4] < .6 and index:Mask("A") == 0)
        statue:Advance(1.2)
        assert(statue:HasOffered("hydro") and statue.components.workable.workable and index:Mask("A") == Elements.hydro.bit)
        assert(a.last_event == "lumine_statue_converted")
    end)

    test("paid ritual resumes after reload without new materials and publishes once", function()
        local index = Setup()
        local a = Player(index, "A")
        local factory = StatueFactory()
        local statue = factory()
        assert(statue:Convert("pyro", a))
        statue:Advance(1.6)
        local data = {}
        statue:OnSave(data)
        assert(data.pending == "pyro" and not data.element and data.remaining < 1.1)
        index = Setup()
        local publishes = 0
        index.publish = function() publishes = publishes + 1 end
        local loaded = factory()
        loaded:OnLoad(data)
        local player = Player(index, "A")
        player.components.inventory.stock = {}
        assert(loaded.pending_element == "pyro" and index:Mask("A") == 0)
        loaded:Advance(1.12)
        assert(loaded.fixed_element == "pyro" and index:Mask("A") == Elements.pyro.bit)
        assert(publishes == 1 and player.components.inventory.spent == 0)
        assert(not loaded:Convert("geo", player))
    end)

    test("shards publish changes and answer zero after a missed removal", function()
        local index = Setup()
        local hooks, handlers, worlds, sent = {}, {}, {}, {}
        local world = {ismastersim = true, components = {}}
        function world:AddComponent(name) self.components[name] = index return index end
        function world:DoPeriodicTask(_, callback) self.recheck = callback end
        local G = {TheWorld = world, ShardList = {caves = true}}
        hooks.add = function(_, name, fn) handlers[name] = fn end
        hooks.get = function(_, name) return name end
        hooks.world = function(name, fn) worlds[name] = fn end
        hooks.send = function(...) sent[#sent + 1] = {...} end
        require("lumine_statue_network").Install(G, hooks)
        worlds.forest(world)
        local player, health = Player(index, "A")
        assert(sent[#sent][1] == "query")
        local statue = StatueFactory()()
        assert(ConvertAndFinish(statue, "wind", player))
        assert(sent[#sent][1] == "mask" and sent[#sent][4] == 1)
        handlers.mask("caves", "A", 3)
        assert(health.maxhealth == 190)
        handlers.mask("caves", "A", 128)
        assert(health.maxhealth == 190)
        world.recheck()
        assert(sent[#sent][1] == "query")
        handlers.mask("caves", "A", 0)
        assert(health.maxhealth == 170)
        statue:Remove()
        handlers.query("caves", "A")
        assert(sent[#sent][1] == "mask" and sent[#sent][4] == 0)
    end)
end
