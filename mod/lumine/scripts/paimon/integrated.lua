-- v6. Only the owning Lua component can attest inventory or persist confirmed memory.
local Camp = require("paimon/advisor_camp")
local Facts = require("paimon/advisor_facts")
local Query = require("paimon/advisor_query")
local Summon = require("paimon/boss_summon")
local Index = require("journey/expedition_index")
local Revision = require("paimon/bridge_revision")
local json = require("json")
local M = {}
local items = {shadowheart="普通暗影中庭", nightmarefuel="噩梦燃料", goldnugget="金块",
    gears="齿轮", flint="燧石", log="木头", boards="木板", cutstone="石砖"}
for _, target in pairs(Query.TARGETS) do
    if target.kind == "item" then items[target.item] = target.name end
end

local function Entry(id)
    if type(id) ~= "string" or #id > 100 then return end
    local kind, key = id:match("^([a-z]+)/([a-z0-9_]+)$")
    if kind then return Index.Entry(kind, key) end
end

function M.Load(data)
    if type(data) ~= "table" then return end
    return {goal = data.revision == Revision.content_rev and Entry(data.goal) and data.goal or nil,
        style = (data.style == "brief" or data.style == "detailed") and data.style or nil,
        revision = Revision.content_rev}
end

local choices = {save="记住本页", brief="简洁答复", detailed="详细答复", forget="忘记目标", clear="清空记忆"}
function M.Memory(state, key, part, clock)
    local memory = M.Load(state.agent_memory) or {revision=Revision.content_rev}
    local pending = state.agent_confirmation
    state.agent_confirmation = nil
    local message
    if key == "confirm" then
        if not pending or pending.expires < clock() or pending.session ~= state.session
            or pending.shard ~= Camp.Shard() then return {text="确认已失效，请重新选择。"} end
        if pending.key == "clear" then memory.goal, memory.style = nil, nil
        elseif pending.key == "forget" then memory.goal = nil
        elseif pending.key == "save" then memory.goal = pending.source
        else memory.style = pending.key end
        state.agent_memory = memory
        state.agent_epoch = (state.agent_epoch or 0) + 1
        state.agent_sources = nil
        message = "已更新本存档的记忆。"
    elseif choices[key] then
        local source = key == "save" and state.agent_sources and state.agent_sources[part]
        if key == "save" and not Entry(source) then return {text="请先用智能问答查阅有出处的手册页。"} end
        state.agent_confirmation = {key=key, source=source, expires=clock()+15, session=state.session, shard=Camp.Shard()}
        return {confirm=true, text="确认" .. choices[key] .. (source and ("「" .. Entry(source).title .. "」") or "") .. "？"}
    end
    local goal = Entry(memory.goal)
    return {text=(message or "") .. "目标：" .. (goal and goal.title or "未保存")
        .. " · 偏好：" .. (memory.style == "detailed" and "详细" or memory.style == "brief" and "简洁" or "默认")}
end

local function Read(state, wanted)
    local marker = state:CampMarker()
    local stock = marker and Camp.Read(state.inst, marker, wanted)
    local site = (wanted.atrium_key or wanted.fossil_piece) and Summon.Read("stalker_atrium", state.inst)
    local rows = {}
    for id in pairs(wanted) do
        local facts = Facts.Evidence(state.inst, id)
        assert(items[id] and facts.available)
        rows[id] = {carried=facts.ingredients[1].carried, camp=stock and (stock[id] or 0) or "unknown",
            applied=id == "atrium_key" and site.key == "inserted" and 1
                or id == "fossil_piece" and site.placed or 0}
    end
    return rows
end

local modes = {chatgpt="AI 智能问答", compatible="兼容模型 · AI", simulation="模拟 · 本机核实", verified_evidence="正文降级 · 已核实",
    local_fallback="AI 回退 · 本机核实", ["local"]="本机提示"}
local causes = {
    model_busy="模型繁忙", circuit_open="模型连续失败，已暂缓调用", model_timeout="模型超时",
    total_timeout="本轮时间已用完", token_budget="本轮用量已达预算", usage_unknown="未获得完整用量，已停止补查",
    model_unavailable="模型不可用", invalid_plan="模型格式不符", round_budget="已达轮数上限",
    tool_budget="已达工具上限", connect_failed="模型连接失败", rate_limited="请求过于频繁",
}
local function Present(state, job, reply)
    local now = Read(state, job.rows)
    for id, old in pairs(job.rows) do
        if old.carried ~= now[id].carried or old.camp ~= now[id].camp or old.applied ~= now[id].applied then
            return {agent="物资已变", fact="物资已变化，旧答复已丢弃。请重新提问。"}
        end
    end
    assert(modes[reply.origin] and type(reply.answer) == "string" and #reply.answer <= 2400)
    assert(type(reply.docs) == "table" and type(reply.items) == "table" and #reply.docs + #reply.items <= 8)
    local refs, sources, pages, needed, lines = {}, {}, {}, {}, {}
    for i, doc in ipairs(reply.docs) do
        local entry = assert(Entry(doc.source_id))
        assert(entry.body == doc.text)
        local kind, id = doc.source_id:match("^([a-z]+)/([a-z0-9_]+)$")
        refs[i] = {source_id=doc.source_id, jump={kind=kind, id=id}}
        sources[i] = doc.source_id
        pages[i] = {source=entry.title, part=i, text=entry.body}
        for _, target in pairs(Summon.GUIDES) do
            if target.kind == kind and target.guide == id then
                for _, pair in ipairs(target.items) do needed[pair[1]] = pair[2] end
            end
        end
    end
    for _, id in ipairs(reply.items) do
        local row = assert(now[id])
        local line = items[id] .. " · 随身 " .. row.carried
            .. (row.camp == "unknown" and "，营地待核实" or "，营地 " .. row.camp)
        if row.applied > 0 then line = line .. "，已放置 " .. row.applied end
        if needed[id] then
            local gap = math.max(0, needed[id] - row.carried - row.applied)
            line = line .. "，需求 " .. needed[id] .. (gap == 0 and "，数量足够" or "，按清单还差 " .. gap)
            if gap > 0 and type(row.camp) == "number" and row.camp > 0 then
                line = line .. "，可回营取 " .. math.min(gap, row.camp)
            end
        end
        lines[#lines+1] = line .. "。"
    end
    if next(needed) and #lines > 0 then lines[#lines+1] = "仅计已核实的物资和放置量，召唤现场仍需确认。" end
    if reply.answer ~= "" then lines[#lines+1] = reply.answer end
    if reply.origin == "local_fallback" then
        lines[#lines+1] = (causes[reply.reason] or "AI 未完成") .. "，仅保留已核实的内容。"
    end
    local summary = table.concat(lines, "\n")
    if pages[1] then
        if summary ~= "" then
            if job.style == "detailed" or reply.origin == "local_fallback" then
                table.insert(pages, 1, {text=summary, part=1, source=pages[1].source})
            else pages[1].text = summary end
        end
    else
        assert(summary ~= "")
        pages[1] = {text=summary}
    end
    local data = {agent=modes[reply.origin], query_answer={pages=pages, guide=true}}
    assert(#json.encode(data) < 8000)
    state.query_sources, state.agent_sources = refs, sources
    return data, true
end

function M.Start(state, question, api)
    local actor, user, session, shard = state.inst, state.inst.userid, state.session, Camp.Shard()
    local memory = M.Load(state.agent_memory) or {}
    local scope = table.concat({state.bridge_load, actor.GUID, state.serial, shard, state.agent_epoch or 0}, ":")
    state.agent_serial = (state.agent_serial or 0) + 1
    local job = {expires=api.clock()+72, rows={}, style=memory.style}
    state.agent_job = job
    local function Current()
        return state.agent_job == job and state.session == session and actor.userid == user
            and Camp.Shard() == shard and api.allowed()
    end
    local function Packet(kind, data)
        data = data or {}
        data.kind, data.token, data.scope = kind, job.token, scope
        data.request_id = "agent" .. job.id
        data.protocol_version, data.content_rev, data.mod_version = 6, Revision.content_rev, Revision.mod_version
        return json.encode(data)
    end
    job.id = state.agent_serial
    function job.close(accepted)
        if state.agent_job ~= job then return end
        state.agent_job = nil
        if job.token then pcall(api.query, Packet(accepted and "ack" or "cancel"), function() end) end
    end
    local function Fail(reason)
        if not Current() then return job.close() end
        job.close()
        api.publish({agent="智能问答未完成", fact=(causes[reason] or "服务不可用、请求已过期或证据核实失败") .. "。可稍后重试或使用离线问答。"})
    end
    function job.tick()
        if not Current() or api.clock() >= job.expires then Fail() end
    end
    local Send
    local function Handle(raw, success, status)
        if status == 429 then return Fail("rate_limited") end
        assert(success and status == 200 and type(raw) == "string" and #raw <= 12288)
        local reply = json.decode(raw)
        assert(reply.protocol_version == 6 and reply.mod_version == Revision.mod_version
            and reply.content_rev == Revision.content_rev and reply.scope == scope
            and reply.request_id == "agent" .. job.id and type(reply.token) == "string" and #reply.token == 32
            and (not job.token or job.token == reply.token))
        job.token = reply.token
        if reply.kind == "waiting" then
            actor:DoTaskInTime(.35, function() Send("poll") end)
        elseif reply.kind == "inventory" then
            local id = reply.item_id
            assert(items[id] and not job.rows[id] and type(reply.call_id) == "string" and #reply.call_id == 16)
            local row = Read(state, {[id]=true})[id]
            job.rows[id] = row
            Send("observe", {call_id=reply.call_id, item_id=id, carried=row.carried, camp=row.camp, applied=row.applied})
        elseif reply.kind == "final" then
            local data, accepted = Present(state, job, reply)
            job.close(accepted)
            api.publish(data)
        else Fail(reply.reason) end
    end
    Send = function(kind, fields)
        if not Current() or api.clock() >= job.expires then return Fail() end
        local handled = false
        local ok = pcall(api.query, Packet(kind, fields), function(...)
            if handled or not Current() then return end
            handled = true
            if api.clock() >= job.expires or not pcall(Handle, ...) then Fail() end
        end)
        if not ok then Fail() end
    end
    Send("start", {question=question, goal=memory.goal or "", style=memory.style or ""})
end
return M
