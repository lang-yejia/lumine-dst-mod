-- Engine boundaries for the headless RPC and HTTP replay. All query decisions and
-- tool payloads below are produced by the shipped Mod.
local function Class(init)
    local class = {}
    class.__index = class
    return setmetatable(class, {__call = function(_, ...)
        local self = setmetatable({}, class)
        init(self, ...)
        return self
    end})
end
_G.Class = Class

local now, serial = 0, 0
local cave, bridge_enabled = true, true
local entities, counts, reads = {}, {}, {}
local function Read(kind) reads[kind] = (reads[kind] or 0) + 1 end
local bag = {fossil_piece = 5, shadowheart = 1}
for _, ingredient in ipairs(fixture_ingredients) do
    bag[ingredient.type] = ingredient.amount
end
local notes, pending = {}, {}
local opened
_G.GetTime = function() return now end
_G.TheShard = {GetShardId = function() return cave and "2" or "1" end}
_G.EQUIPSLOTS = {}
_G.STRINGS = {NAMES = {ATRIUM_KEY = "远古钥匙", FOSSIL_PIECE = "化石碎片", SHADOWHEART = "暗影中庭",
    ALTERGUARDIANHATSHARD = "启迪碎片", VAULT_KEY = "圣所钥石", DREADSTONE = "绝望石",
    LUMINE_TRAVEL_MULTITOOL_REFINED = "精制旅人折叠工具", NIGHTMAREFUEL = "噩梦燃料", GOLDNUGGET = "金块"}}

local function Entity(prefab, x, components, tags)
    serial = serial + 1
    local inst = {prefab = prefab, GUID = serial, x = x, components = components or {}, tags = tags or {}}
    function inst:IsValid() return not self.removed end
    function inst:HasTag(tag) return self.tags[tag] == true end
    function inst:HasAnyTag(...) return false end
    function inst:GetDistanceSqToInst(other) return (self.x - other.x)^2 end
    function inst:ListenForEvent() end
    function inst:RemoveEventCallback() end
    inst.Transform = {GetWorldPosition = function() return inst.x, 0, 0 end}
    entities[#entities + 1] = inst
    return inst
end

local world_advisor = require("components/lumineadvisorworld")()
_G.TheWorld = {ismastersim = true, state = {cycles = 5, phase = "night", isnight = true},
    components = {lumineadvisorworld = world_advisor, stalkermanager = {StalkerExists = function() return false end}},
    HasTag = function(_, tag) return cave and tag == "cave" end}
_G.TheSim = {
    FindEntities = function(_, x, y, z, radius, tags)
        Read("entities")
        local found = {}
        for _, inst in ipairs(entities) do
            if inst:IsValid() and math.abs(inst.x - x) <= radius and (not tags or inst:HasTag(tags[1])) then
                found[#found + 1] = inst
            end
        end
        return found
    end,
    QueryServer = function(_, url, callback, method, body)
        pending[#pending + 1] = {url, callback, body}
    end,
}
_G.GetValidRecipe = function(id)
    if id == "lumine_travel_multitool_refined" then
        return {ingredients = fixture_ingredients, level = {SCIENCE = 2}, product = id}
    end
end
_G.RoundBiasedUp = function(n) return math.floor(n + .5) end
_G.CanPrototypeRecipe = function(level, accessible) return (accessible.SCIENCE or 0) >= (level.SCIENCE or 0) end
package.loaded["paimon/guide"] = {AdvisorLocation = function() end}

local owner = Entity("lumine", 0, {
    areaaware = {CurrentlyInTag = function(_, tag) return tag == "Atrium" end},
    inventory = {FindItem = function() end, Has = function(_, id, required)
        Read("inventory")
        local n = bag[id] or 0
        return n >= required, n
    end},
    luminejourney = {experienced = {}, done = {}},
    builder = {ingredientmod = 1, accessible_tech_trees = {SCIENCE = 2},
        CanLearn = function() return true end, KnowsRecipe = function() return false end,
        HasIngredients = function(_, recipe)
            for _, ingredient in ipairs(recipe.ingredients) do
                if (bag[ingredient.type] or 0) < ingredient.amount then return false end
            end
            return true
        end},
}, {lumine = true})
owner.userid = "test-solo"
owner._paimon = Entity("lumine_paimon", 0)
owner._paimon.owner = owner
function owner:DoPeriodicTask() end
function owner:IsInLight() return true end
function owner:AddComponent(name) self.components[name] = require("components/" .. name)(self) end
_G.ThePlayer, _G.AllPlayers = owner, {owner}

local gate = Entity("atrium_gate", 3, {pickable = {caninteractwith = true}, trader = {enabled = false}})
function gate:IsWaitingForStalker() return self.components.pickable.caninteractwith and not self.blocked end
world_advisor:RegisterJourneySite(gate)
local mound = Entity("fossil_stalker", 3, {}, {structure = true})
mound.removed, mound.form, mound.moundsize = true, 1, 8
local marker = Entity("lumine_advisor_camp", 0)
world_advisor:SetCamp(marker, owner.userid)
for item, amount in pairs({fossil_piece = 3, alterguardianhatshard = 1, dreadstone = 9}) do
    counts[item] = amount
    Entity(item, 1, {inventoryitem = {}, stackable = {StackSize = function() return counts[item] end}})
end

local init, rpc
local config = {bridge_enabled = bridge_enabled, open_guide = function(_, id, kind) opened = kind .. "/" .. id end}
require("paimon/advisor").Install(_G, {
    AddPlayerPostInit = function(callback) init = callback end,
    AddModRPCHandler = function(_, _, callback) rpc = callback end,
    AddClientModRPCHandler = function() end,
    GetClientModRPC = function() end,
    SendModRPCToClient = function(_, _, session, kind, data)
        notes[kind] = require("json").decode(data)
    end,
}, config)
init(owner)
local advisor = owner.components.lumineadvisor
advisor.camp_shard = "2"
advisor.goal = "journey_lunar"
rpc(owner, "open")

local F = {advisor = advisor, notes = notes, gate = gate, bag = bag, counts = counts}
function F.ResetReads()
    reads = {}
end
function F.Reads()
    return reads
end
function F.Call(action, text)
    now = now + .3
    notes.answer, notes.bridge = nil, nil
    rpc(owner, action, advisor.session, text or "")
    return notes.answer
end
function F.Tick()
    now = now + .76
    advisor.bridge:Tick()
end
function F.Next()
    local row = table.remove(pending, 1)
    if row then return row[1], row[2], row[3] end
end
function F.Cave(value)
    cave = value
    advisor.journey_cache = nil
end
function F.Rift(enabled, active, mutation)
    TheWorld.components.riftspawner = {
        GetLunarRiftsEnabled = function() Read("rift") return enabled end,
        IsLunarPortalActive = function() Read("rift") return active end,
    }
    _G.TUNING = {SPAWN_MUTATED_DEERCLOPS = mutation, SPAWN_MUTATED_BEARGER = mutation, SPAWN_MUTATED_WARG = mutation}
end
function F.SetDay(day)
    TheWorld.state.cycles = day - 1
end
function F.Reload(in_cave)
    rpc(owner, "close", advisor.session)
    local json = require("json")
    local save = json.decode(json.encode(advisor:OnSave()))
    advisor.lunar_rift_observation = nil
    F.Cave(in_cave)
    advisor:OnLoad(save)
    now = now + .6
    rpc(owner, "open")
end
function F.Mound(present, form, count)
    mound.removed, mound.form, mound.moundsize = not present, form or 1, count or 8
end
function F.Night(value)
    TheWorld.state.isnight = value
end
function F.ElsewhereCamp(value)
    advisor.camp_shard = value and "1" or "2"
    advisor.camp_history = advisor.camp_history or {}
    advisor.camp_history["journey_shadow:weaver"] = {shard = "1", day = 3, counts = {fossil_piece = 4}}
    advisor.declared.journey_shadow = {fossil_piece = 9}
    advisor.camp_cache = nil
end
function F.CompleteShadow(value)
    world_advisor.journey.shadow_complete = value
    advisor.journey_cache = nil
end
function F.Offline()
    config.bridge_enabled = false
end
function F.EnableAI()
    config.ai_planner = true
end
function F.Source()
    return opened
end
return F
