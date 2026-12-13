local Camp = require("paimon/advisor_camp")

local M = {}

local function Flag(value)
    if type(value) == "boolean" then return value and "yes" or "no" end
    return "unknown"
end

-- The native riftspawner owns shard-local state. The cave component cannot report a surface rift.
function M.Read(advisor, spec)
    local cave = TheWorld:HasTag("cave")
    local rift = not cave and TheWorld.components and TheWorld.components.riftspawner
    local data = {scope = cave and "cave" or "surface", enabled = "unknown", active = "unknown", mutation = "unknown"}
    if rift then
        if rift.GetLunarRiftsEnabled then data.enabled = Flag(rift:GetLunarRiftsEnabled()) end
        if rift.IsLunarPortalActive then data.active = Flag(rift:IsLunarPortalActive()) end
    end
    if not cave then data.mutation = Flag(TUNING and TUNING[spec.mutation_tuning]) end
    local day, history = Camp.Day(), advisor.lunar_rift_observation
    if data.active == "unknown" and data.mutation ~= "no" and day and history and history.day <= day then
        data.history = history
    end
    return data
end

function M.Load(observation)
    if type(observation) == "table" and (observation.active == "yes" or observation.active == "no")
        and type(observation.shard) == "string" and observation.shard:match("^[%w_%-]+$") and #observation.shard <= 48
        and type(observation.day) == "number" and observation.day >= 1 and observation.day <= 1000000
        and observation.day % 1 == 0 then
        return {scope = "surface", shard = observation.shard, day = observation.day, active = observation.active}
    end
end

function M.Remember(advisor, evidence)
    local live = evidence.boss_world
    if live and live.scope == "surface" then
        local record = M.Load({shard = Camp.Shard(), day = Camp.Day(), active = live.active})
        if record then advisor.lunar_rift_observation = record end
    end
end

function M.AnswerFacts(live)
    local status = live.active == "yes" and "地表当前有活跃月亮裂隙。"
        or live.active == "no" and "地表当前没有活跃月亮裂隙。"
        or live.scope == "cave" and "身在洞穴，地表月亮裂隙待核实。"
        or "当前月亮裂隙活动待核实。"
    local unlock = live.enabled == "yes" and "裂隙功能已开启。"
        or live.enabled == "no" and "裂隙功能未开启。"
        or "裂隙功能开关待核实。"
    local next_step
    if live.mutation == "no" then
        next_step = "当前世界设置关闭了这种附身。"
    elseif live.active == "yes" then
        next_step = live.mutation == "yes" and "裂隙和附身设置已满足。先找普通首领，尸体条件仍需现场核实。"
            or "这种附身的世界设置待核实。"
    elseif live.active == "no" then
        next_step = live.enabled == "no" and "先开启裂隙，再等地表出现活跃裂隙。"
            or "等地表出现活跃裂隙再尝试附身。"
    else
        next_step = "先到地表核实裂隙是否活跃。"
    end
    local history = live.history
    local note = history and ("第 " .. history.day .. " 天在地表核实"
        .. (history.active == "yes" and "有活跃裂隙。回地表复查，若仍活跃再找普通首领。"
            or "无活跃裂隙。回地表复查，若仍未出现就等裂隙。"))
    return status, unlock, next_step, note
end

function M.Status(live)
    local status, unlock, next_step, note = M.AnswerFacts(live)
    return status .. unlock, note or next_step
end

return M
