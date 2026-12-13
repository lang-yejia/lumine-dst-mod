local Facts = require("paimon/advisor_facts")

local M = {}
local WEAVER = "stalker_atrium"
local BONE_COUNT = 8
local GATE_RADIUS = 30
local BONE_RADIUS = 8.5 -- Native fossil_mound ATRIUM_RANGE.

M.GUIDES = {
    [WEAVER] = {
        title = "远古织影者",
        aliases = {"远古织影者", "暗影织影者", "暗影编织者", "远古编织者", "织影者", "ancient fuelweaver", "fuelweaver", "stalker_atrium"},
        kind = "shadow", guide = "weaver",
        conditions = "在洞穴暗影中庭，给远古大门插钥匙并确认它可召唤。在门旁用八块化石碎片拼成正确骨架，等原版判定入夜且无其他织影者，再交普通暗影中庭。",
        items = {{"atrium_key", 1}, {"fossil_piece", BONE_COUNT}, {"shadowheart", 1}},
    },
}

local function Flag(value)
    if value == true then return "yes" end
    if value == false then return "no" end
    return "unknown"
end

local function NearbyGate(owner)
    local advisor = TheWorld.components.lumineadvisorworld
    local nearest, best = nil, GATE_RADIUS * GATE_RADIUS
    for gate in pairs(advisor and advisor.journey_sites.atrium_gate or {}) do
        if gate:IsValid() and not gate:HasTag("INLIMBO") then
            local distance = owner:GetDistanceSqToInst(gate)
            if distance < best or (distance == best and nearest and gate.GUID < nearest.GUID) then
                nearest, best = gate, distance
            end
        end
    end
    return nearest
end

local function ReadWeaver(owner)
    local cave = TheWorld:HasTag("cave")
    local site = {shard = cave and "cave" or "surface", atrium = "unknown", key = "unknown",
        gate = "unknown", bones = "unknown", night = "unknown", stalker = "unknown"}
    if not cave then return site end
    local area = owner.components.areaaware
    if area and area.CurrentlyInTag then site.atrium = Flag(area:CurrentlyInTag("Atrium")) end
    site.night = Flag(TheWorld.state.isnight)
    local stalkers = TheWorld.components.stalkermanager
    if stalkers and stalkers.StalkerExists then
        local exists = stalkers:StalkerExists()
        -- The native manager may return nil when no stalker is registered.
        site.stalker = exists and "yes" or "no"
    end
    if site.atrium ~= "yes" then return site end
    local gate = NearbyGate(owner)
    if not gate then return site end
    local waiting = gate.IsWaitingForStalker and gate:IsWaitingForStalker()
    if waiting == true then site.gate = "ready"
    elseif waiting == false then site.gate = "blocked" end
    local pickable, trader = gate.components.pickable, gate.components.trader
    if waiting or (pickable and pickable.caninteractwith == true) then
        site.key = "inserted"
    elseif pickable and pickable.caninteractwith == false and trader and trader.enabled == true then
        site.key = "empty"
    end

    local x, y, z = gate.Transform:GetWorldPosition()
    local best_size = 0
    for _, mound in ipairs(TheSim:FindEntities(x, y, z, BONE_RADIUS, {"structure"}, {"INLIMBO"})) do
        if mound.prefab == "fossil_stalker" and mound:IsValid() then
            if mound.form == 1 and type(mound.moundsize) == "number" and mound.moundsize % 1 == 0
                and mound.moundsize >= 1 and mound.moundsize <= BONE_COUNT then
                best_size = math.max(best_size, mound.moundsize)
            elseif mound.form == 2 or mound.form == 3 then
                site.bones = "wrong"
            end
        end
    end
    if best_size > 0 then
        site.placed = best_size
        site.bones = best_size == BONE_COUNT and "ready" or "partial"
    end
    return site
end

local SITE_READERS = {[WEAVER] = ReadWeaver}

function M.Read(id, owner)
    return SITE_READERS[id](owner)
end

function M.Required(id, site, item, amount)
    if id == WEAVER and item == "atrium_key" and site.key ~= "empty" then return 0 end
    if id == WEAVER and item == "fossil_piece" then return amount - (site.placed or 0) end
    return amount
end

function M.Ingredients(id, owner, site)
    local parts = {}
    if not owner.components.inventory then return parts end
    for _, item in ipairs(M.GUIDES[id].items) do
        local required = M.Required(id, site, item[1], item[2])
        if required > 0 then
            local part = Facts.Evidence(owner, item[1]).ingredients[1]
            part.required = required
            parts[#parts + 1] = part
        end
    end
    return parts
end

function M.AnswerFacts(site, parts)
    local notes = {}
    local function Add(kind, text)
        notes[#notes + 1] = {kind = kind, text = text}
    end
    if site.shard == "surface" then
        Add("unknown", "地表无法核实洞穴大门、骨架和召唤时机。")
        Add("action", "到暗影中庭后再查。")
        return notes
    end
    if site.atrium ~= "yes" then
        Add("unknown", "尚未核实你在洞穴暗影中庭内。")
        Add("action", "到远古大门附近再查。")
        return notes
    end
    if site.key == "inserted" then Add("live", "钥匙已插入。")
    elseif site.key == "empty" then Add("live", "大门未插钥匙。")
    else Add("unknown", "大门及插钥匙状态待核实。") end
    local missing = false
    for _, part in ipairs(parts) do
        local shortage = part.required - part.carried
        if shortage > 0 then
            missing = true
            local extra = (part.id or part.item) == "fossil_piece" and site.bones == "unknown" and "按新骨架计，" or ""
            local fetch = math.min(shortage, part.camp or 0)
            Add("blocker", extra .. "随身缺" .. part.name .. " ×" .. shortage
                .. (fetch > 0 and "，可从营地取回 ×" .. fetch or "") .. "。")
        end
    end
    if site.bones == "unknown" then Add("unknown", "正确骨架待核实。")
    elseif site.bones == "wrong" then Add("blocker", "附近骨架形态不对。")
    elseif site.bones == "partial" then Add("blocker", "骨架未拼完。")
    end
    if site.night == "unknown" then Add("unknown", "夜间判定待核实。")
    elseif site.night == "no" then Add("action", "等到夜间。")
    end
    if site.stalker == "yes" then Add("live", "已有织影者。")
    elseif site.stalker == "unknown" then Add("unknown", "织影者状态待核实。")
    end
    if site.gate == "blocked" and site.key ~= "empty" then Add("live", "大门当前不可召唤。")
    elseif site.gate == "unknown" and site.key == "inserted" then Add("unknown", "大门可召唤状态待核实。")
    end
    if #parts == 0 then Add("unknown", "随身物品待核实。")
    elseif not missing and site.key == "inserted" and site.gate == "ready" and site.bones == "ready"
        and site.night == "yes" and site.stalker == "no" then
        Add("action", "已满足召唤条件，向正确骨架交普通暗影中庭。")
    end
    return notes
end

function M.Status(site, parts)
    local notes = M.AnswerFacts(site, parts)
    for index, row in ipairs(notes) do notes[index] = row.text end
    return table.concat(notes)
end

return M
