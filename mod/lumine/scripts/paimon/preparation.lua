-- One server-owned plan per open window. HTTP callbacks execute serially on the game thread.
local AIQuery = require("paimon/ai_query")
local Camp = require("paimon/advisor_camp")
local Contract = require("paimon/bridge_contract")
local Current = require("paimon/bridge_revision")
local JourneyFacts = require("paimon/advisor_journey_facts")
local Summon = require("paimon/boss_summon")
local json = require("json")

local M = {target = "stalker_atrium", goal = "journey_shadow"}
local function Equal(a, b)
    if type(a) ~= "table" then return a == b end
    if type(b) ~= "table" then return false end
    for k, v in pairs(a) do if not Equal(v, b[k]) then return false end end
    for k in pairs(b) do if a[k] == nil then return false end end
    return true
end

local function Read(state, camp)
    local query = AIQuery.Bind({reads = {
        {tool = "world", target = M.target, camp = camp}, {tool = "tracking"},
    }}, M.goal)
    local world = JourneyFacts.ReadWorld(TheWorld, state.inst, TheWorld:HasTag("cave"))
    return {bundle = Contract.QueryView(state, query).evidence,
        complete = world.shadow_complete ~= nil, camp_available = state:CampMarker() ~= nil}
end

local function Missing(evidence)
    for _, row in ipairs(evidence.bundle.parts[1].materials or {}) do
        if row.required > row.carried then return true end
    end
    return false
end

local function Pages(evidence, first)
    local boss = evidence.bundle.parts[1]
    local site, rows = boss.site, boss.materials or {}
    local facts, items = {}, {}
    for _, note in ipairs(Summon.AnswerFacts(site, rows)) do
        if note.kind ~= "blocker" or site.bones == "wrong" then facts[#facts + 1] = note.text end
    end
    if site.gate == "ready" then facts[#facts + 1] = "大门可用。" end
    if site.placed then facts[#facts + 1] = "正确骨架已放 " .. site.placed .. " 块。" end
    if site.bones == "wrong" then facts[#facts + 1] = "先重拼正确骨架。" end
    if site.key == "empty" then facts[#facts + 1] = "备好远古钥匙后插入大门。" end
    if site.stalker == "yes" then facts[#facts + 1] = "先处理现有织影者。" end
    if site.shard == "cave" and site.atrium == "yes" and not Missing(evidence)
        and site.bones ~= "ready" and site.bones ~= "wrong" and #rows > 0 then
        facts[#facts + 1] = "到门旁检查并拼好八块化石的骨架。"
    end
    for _, row in ipairs(rows) do
        local gap = row.required - row.carried
        local line = row.name .. " · 随身 " .. row.carried .. "/" .. row.required
        if gap > 0 then
            line = line .. "，缺 " .. gap
            if row.camp == nil then
                line = line .. "，营地待核实"
            else
                local fetch = math.min(gap, row.camp)
                if fetch > 0 then line = line .. "，从营地取回 ×" .. fetch end
                if fetch < gap then line = line .. "，另找 ×" .. (gap - fetch) end
            end
        end
        items[#items + 1] = line .. "。"
    end
    if site.bones == "unknown" then items[#items + 1] = "化石按新骨架计算。" end
    local a, b = "现场 · " .. table.concat(facts), "物资 · " .. table.concat(items, "\n")
    if first == "supplies" then a, b = b, a end
    return {{text = a, part = 1, source = "远古织影者"}, {text = b, part = 1, source = "远古织影者"},
        {text = Summon.GUIDES[M.target].conditions, part = 1, source = "远古织影者"}}
end

function M.Start(state, api)
    state.prepare_serial = (state.prepare_serial or 0) + 1
    local function Token(object) return tostring(object):gsub("[^%w]", "") end
    local scope = {actor = Token(state.inst) .. "p" .. state.inst.GUID, load = state.bridge_load,
        window = state.serial, shard = Camp.Shard()}
    local session, userid = state.session, state.inst.userid
    local id = "prepare" .. state.prepare_serial
    local job = {expires = api.clock() + 20, phase = "start"}
    state.preparation = job
    local function CurrentWindow()
        return state.preparation == job and state.session == session and state.serial == scope.window
            and state.context == M.goal and state.inst.userid == userid and state.bridge_load == scope.load
            and Camp.Shard() == scope.shard and api.allowed()
    end
    local function Finish(status, fact)
        if state.preparation ~= job then return end
        state.preparation = nil
        api.publish({preparation = status, fact = fact})
    end
    local function Fail()
        Finish("unavailable", "准备计划暂不可用，未更改追踪。可重试或使用离线问答。")
    end
    local function Stale()
        Finish("facts_changed", "准备条件已变，未更改追踪。请重新制定计划。")
    end
    function job.tick()
        if not CurrentWindow() then state.preparation = nil
        elseif api.clock() >= job.expires then Finish("expired", "准备计划已过期，未更改追踪。") end
    end
    local function Send(kind, msg)
        msg.protocol_version, msg.mod_version, msg.content_rev = 4, Current.mod_version, Current.content_rev
        msg.scope, msg.kind, msg.request_id, msg.run_id = scope, kind, id, job.run
        local body = json.encode(msg)
        if #body > Contract.max_bytes then return Fail() end
        local handled = false
        local ok = pcall(api.query, body, function(raw, success, status)
            if handled or not CurrentWindow() then return end
            handled = true
            if api.clock() >= job.expires then return job.tick() end
            if not success or status ~= 200 or type(raw) ~= "string" or #raw > Contract.max_bytes then return Fail() end
            local valid, reply = pcall(json.decode, raw)
            if not valid or type(reply) ~= "table" or reply.protocol_version ~= 4
                or reply.mod_version ~= Current.mod_version or reply.content_rev ~= Current.content_rev
                or not Equal(scope, reply.scope) or reply.request_id ~= id
                or type(reply.run_id) ~= "string" or #reply.run_id ~= 32 or not reply.run_id:match("^%x+$")
                or job.run and job.run ~= reply.run_id then return Fail() end
            job.run = reply.run_id
            if reply.kind == "tool_request" then
                if reply.tool == "world" and job.phase == "start" then
                    job.phase = "world"
                elseif reply.tool == "camp" and job.phase == "world" and job.evidence.camp_available
                    and Missing(job.evidence) and job.evidence.bundle.parts[1].site.stalker ~= "yes" then
                    if not Equal(job.evidence, Read(state, false)) then return Stale() end
                    job.phase = "camp"
                else return Fail() end
                job.camp = job.phase == "camp"
                job.evidence = Read(state, job.camp)
                return Send("tool_result", {tool = reply.tool, evidence = job.evidence})
            end
            if reply.status == "facts_changed" then return Stale() end
            if not job.evidence then return Fail() end
            if not Equal(job.evidence, Read(state, job.camp)) then return Stale() end
            if kind == "confirm" then
                if job.phase ~= "confirm" or reply.kind ~= "result" or reply.status ~= "approved"
                    or job.evidence.complete then return Fail() end
                state.preparation, state.journey_cache = nil, nil
                if not state:Track(M.goal) then
                    return api.publish({preparation = "facts_changed", fact = "目标已失效，未更改追踪。"})
                end
                state:ClearMark()
                state.publish("view", state:View(M.goal), true)
                return api.publish({preparation = "approved", fact = "已确认追踪暗影主线。"})
            end
            if reply.kind ~= "candidate" and not (reply.kind == "result" and reply.status == "plan_only") then
                return Fail()
            end
            if reply.first ~= "site" and reply.first ~= "supplies" then return Fail() end
            local pages = Pages(job.evidence, reply.first)
            local result = {preparation = "ready", query_answer = {pages = pages, text = pages[1].text}}
            state.query_sources = {job.evidence.bundle.parts[1].reference}
            if reply.kind == "candidate" and reply.goal == M.goal and not job.evidence.complete
                and (state.goal ~= M.goal or state.pause) then
                job.phase, job.expires = "candidate", api.clock() + 60
                result.candidate = {goal = M.goal, id = job.run, preparation = true}
            else
                state.preparation = nil
                pages[1].text = (job.evidence.complete and "暗影主线已结算。" or "已在追踪暗影主线。") .. pages[1].text
            end
            api.publish(result)
        end)
        if not ok then Fail() end
    end
    function job.confirm(run)
        if not CurrentWindow() or run ~= job.run or job.phase ~= "candidate" then return false end
        if api.clock() >= job.expires then job.tick(); return true end
        job.phase = "confirm"
        Send("confirm", {approved = true, evidence = Read(state, job.camp)})
        return true
    end
    Send("start", {target = M.target})
end

return M
