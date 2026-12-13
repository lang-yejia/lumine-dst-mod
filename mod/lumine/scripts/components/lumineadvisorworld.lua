local Bosses = require("paimon/advisor_rules").BOSSES
local Facts = require("paimon/advisor_journey_facts")
local JOURNEY_FLAGS = {"lunar_robot", "shadow_complete", "shadow_gate"}

local AdvisorWorld = Class(function(self, inst)
    self.camps = {}
    self.defeated = {}
    self.journey, self.journey_revision = {}, 0
    self.journey_sites = {atrium_gate = {}, charlie_boss_trial = {}}
    if not inst then return end
    inst:ListenForEvent("entity_death", function(_, data)
        local victim = data and data.inst
        if victim and Facts.IsRobotDefeat(inst, victim) then self:RecordJourney("lunar_robot") end
    end)
    inst:ListenForEvent("ms_defeated_shrouden", function() self:RecordJourney("shadow_complete") end)
    for _, event in ipairs({"master_wagbossinfoupdate", "master_charlieinfoupdate",
        "ms_lunarriftmutationsmanager_taskcompleted", "ms_hermitcrab_relocated",
        "ms_wagpunk_floor_kit_deployed", "ms_atriumgate_ritualstatechanged"}) do
        inst:ListenForEvent(event, function() self.journey_revision = self.journey_revision + 1 end)
    end
end)

function AdvisorWorld:RegisterJourneySite(inst)
    local sites = self.journey_sites[inst.prefab]
    sites[inst] = true
    self.journey_revision = self.journey_revision + 1
    inst:ListenForEvent("onremove", function()
        sites[inst] = nil
        self.journey_revision = self.journey_revision + 1
    end)
end

function AdvisorWorld:RecordJourney(id)
    if self.journey[id] then return end
    self.journey[id] = true
    self.journey_revision = self.journey_revision + 1
end

function AdvisorWorld:SetCamp(inst, userid)
    local previous = self.camps[userid]
    if previous and previous ~= inst then previous.camp_owner = nil end
    self.camps[userid] = inst
    inst.camp_owner = userid
end

function AdvisorWorld:RecordBoss(prefab)
    if Bosses[prefab] then self.defeated[prefab] = true end
end

function AdvisorWorld:RemoveCamp(inst)
    if inst.camp_owner and self.camps[inst.camp_owner] == inst then
        self.camps[inst.camp_owner] = nil
    end
end

function AdvisorWorld:OnSave()
    local data = {}
    for boss in pairs(self.defeated) do data[boss] = true end
    if next(self.journey) then data.journey = self.journey end
    return data
end

function AdvisorWorld:OnLoad(data)
    self.defeated, self.journey = {}, {}
    if type(data) ~= "table" then return end
    for boss in pairs(Bosses) do
        if data[boss] == true then self:RecordBoss(boss) end
    end
    for _, id in ipairs(JOURNEY_FLAGS) do
        if type(data.journey) == "table" and data.journey[id] == true then self:RecordJourney(id) end
    end
end

return AdvisorWorld
