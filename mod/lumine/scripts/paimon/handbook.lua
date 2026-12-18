-- The service selects and orders sentences. Only locally verified handbook text is rendered.
local Index = require("journey/expedition_index")
local Current = require("paimon/bridge_revision")
local Camp = require("paimon/advisor_camp")
local json = require("json")
local M = {}
local leads = {["要点"]=true, ["位置"]=true, ["条件"]=true, ["做法"]=true, ["准备"]=true,
    ["注意"]=true, ["下一步"]=true, ["用途"]=true, ["奖励"]=true}

local function Sentences(body)
    local rows, start = {}, 1
    while start <= #body do
        local _, stop = body:find("。", start, true)
        local line = body:sub(start, stop or #body):match("^%s*(.-)%s*$")
        if line ~= "" and line ~= "。" then rows[#rows + 1] = line end
        start = (stop or #body) + 1
    end
    return rows
end

local function Present(reply)
    if reply.status == "live" then
        return {handbook = "手册 · 未查存档", fact = "手册只能说明通用玩法。要核实当前存档，请使用 AI 分析。"}
    elseif reply.status == "insufficient" then
        return {handbook = "手册 · 依据不足", fact = "手册里没有足够依据。请补充对象或换一个问题。"}
    end
    local excerpt = reply.status == "excerpt"
    if not excerpt and (reply.status ~= "answer" or reply.generation ~= "model") then return end
    if type(reply.pages) ~= "table" or #reply.pages < 1 or #reply.pages > 12 then return end
    local pages, references = {}, {}
    for part, selected in ipairs(reply.pages) do
        local jump = selected.jump
        if type(jump) ~= "table" or type(jump.kind) ~= "string" or type(jump.id) ~= "string"
            or selected.source_id ~= jump.kind .. "/" .. jump.id then return end
        local entry = Index.Entry(jump.kind, jump.id)
        if not entry or type(selected.lines) ~= "table" or #selected.lines < 1 or #selected.lines > 16 then return end
        local sentences, lines, last = Sentences(entry.body), {}, nil
        for _, row in ipairs(selected.lines) do
            local line = sentences[row.index]
            if not line or line ~= row.text or (not excerpt and not leads[row.lead]) then return end
            if last ~= row.lead then
                lines[#lines + 1] = (excerpt and "" or row.lead .. " · ") .. line
            else
                lines[#lines] = lines[#lines] .. line
            end
            last = row.lead
        end
        references[part] = {source_id = selected.source_id, jump = jump}
        pages[part] = {source = entry.title, part = part, text = table.concat(lines, "\n")}
    end
    local mode = excerpt and (reply.generation == "mock" and "手册原文" or "AI 未完成 · 手册原文") or "AI 手册答复"
    if reply.retrieval == "lexical" then mode = mode .. " · 词法检索" end
    return {handbook = mode, query_answer = {text = pages[1].text, pages = pages, guide = true}}, references
end

function M.Start(state, question, api)
    state.handbook_serial = (state.handbook_serial or 0) + 1
    local job = {id = "book" .. state.handbook_serial, session = state.session, shard = Camp.Shard(),
        expires = api.clock() + 12}
    state.handbook = job
    local body = json.encode({question = question, request_id = job.id, protocol_version = 5,
        content_rev = Current.content_rev, mod_version = Current.mod_version})
    local function Receive(raw, success, status)
        if state.handbook ~= job or state.session ~= job.session then return end
        state.handbook = nil
        if job.shard ~= Camp.Shard() or api.clock() >= job.expires or not api.allowed() then return end
        if success and status == 200 and type(raw) == "string" and #raw <= 12288 then
            local ok, reply = pcall(json.decode, raw)
            if ok and type(reply) == "table" and reply.kind == "handbook" and reply.request_id == job.id
                and reply.protocol_version == 5 and reply.content_rev == Current.content_rev
                and reply.mod_version == Current.mod_version then
                local valid, result, sources = pcall(Present, reply)
                if valid and result then
                    state.query_sources = sources
                    return api.publish(result)
                end
            end
        end
        api.publish({handbook = "手册查询未完成", fact = "服务或出处核实失败，请重试或使用离线问答。"})
    end
    if not pcall(api.query, body, Receive) then Receive(nil, false) end
end

return M
