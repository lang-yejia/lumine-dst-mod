local Contract = require("paimon/bridge_contract")
local Current = require("paimon/bridge_revision")
local Query = require("paimon/advisor_query")
local AIQuery = require("paimon/ai_query")
local AnswerEvidence = Contract.answer_generation

local Bridge = {}
Bridge.__index = Bridge
local TOPICS = {progress = true, materials = true, recipe = true, compare = true, guide = true, query = true}
local OUTCOMES = {answer = true, clarify = true, insufficient_evidence = true}
local ANALYSIS_MODES = {mock_analysis = true, model_analysis = true, rule_analysis = true, rule_fallback = true}
local ANSWER_FALLBACKS = {insufficient_evidence = true, generation_timeout = true, model_unavailable = true,
    invalid_model_output = true, invalid_evidence_reference = true, incomplete_evidence = true}

local function SameScope(a, b)
    return type(a) == "table" and a.load == b.load and a.shard == b.shard and a.window == b.window
end

local function Equal(a, b)
    if type(a) ~= "table" then return a == b end
    if type(b) ~= "table" then return false end
    for key, value in pairs(a) do if not Equal(value, b[key]) then return false end end
    for key in pairs(b) do if a[key] == nil then return false end end
    return true
end

local function PartReferences(evidence)
    if not evidence.parts then return end
    local refs = {}
    for index, part in ipairs(evidence.parts) do refs[index] = part.reference end
    return refs
end

function Bridge.New(options)
    return setmetatable({clock = options.clock, query = options.query, json = options.json,
        current = options.current, publish = options.publish, resolve = options.resolve, routes = options.routes,
        remember = options.remember,
        serial = 0, memory = {}}, Bridge)
end

function Bridge:Message(job, kind, fields)
    local data = fields or {}
    data.protocol_version, data.mod_version, data.content_rev =
        job.protocol, Current.mod_version, Current.content_rev
    data.scope, data.request_id, data.fact_rev, data.kind = job.scope, job.id, job.revision, kind
    return data
end

function Bridge:Cancel()
    local job = self.job
    self.job, self.citation, self.candidate = nil, nil, nil
    if job then
        pcall(self.query, self.json.encode(self:Message(job, "cancel")), function() end, job.protocol)
    end
end

function Bridge:Reset()
    self:Cancel()
    self.memory = {}
    self:ClearAIContext()
end

function Bridge:ClearAIContext()
    self.ai_memory, self.ai_followup = nil, nil
end

function Bridge:RememberClarification(job, pending, completed)
    local previous = job.followup
    local repeated = previous and ((pending.options and Equal(pending.options, previous.options))
        or (pending.task and Equal(pending.task, previous.task)))
    self.ai_followup = {scope = job.scope, messages = {
        question = repeated and previous.question or job.question,
        clarify = pending.clarify, options = pending.options, task = pending.task,
        completed = completed or (repeated and previous.completed or nil),
    }}
end

function Bridge:PublishQuery(job, view, result)
    local evidence = view.evidence
    local reference = evidence.reference
    local entry = reference and self.resolve(reference)
    if result.pages then
        result.query_answer = {pages = result.pages, text = result.pages[1].text, guide = true}
        result.pages = nil
    else
        result.query_answer = Query.Answer(job.query, evidence, result.focus)
    end
    result.source = entry and entry.title
    result.query_ref, result.query_refs = reference, PartReferences(evidence)
    result.focus = nil
    if job.ai then
        self.ai_memory = {scope = job.scope, reads = job.ai_reads}
        self.ai_followup = nil
        if job.ai_pending then
            self:RememberClarification(job, job.ai_pending, job.ai_reads)
            result.query_answer.clarify = job.ai_pending.clarify
        end
        self.remember(evidence)
    end
    self.publish(result)
end

function Bridge:Fail(job, reason)
    if self.job ~= job then return end
    local visible = self.current(job, true)
    local view = visible and job.query and self.current(job)
    self:Cancel()
    if job.ai and visible then
        if view and job.reads[1] and (job.draft or not job.ai_pending or self.clock() < job.expires) then
            self:PublishQuery(job, view, {analysis = true, mode = "model_analysis",
                answer_status = job.draft and "fallback" or nil,
                answer_fallback = job.draft and (reason or (self.clock() >= job.expires and "generation_timeout"
                    or "model_unavailable")) or nil})
        else
            self.publish({unavailable = true, ai_unavailable = true})
        end
    elseif view then
        self:PublishQuery(job, view, {unavailable = true})
    elseif visible then
        self.publish({unavailable = true})
    end
end

function Bridge:Start(scope, revision, goal, question, analysis, query_context, query)
    self:Cancel()
    self.serial = self.serial + 1
    local job = {scope = scope, id = "q" .. self.serial, revision = revision, goal = goal,
        expires = self.clock() + Contract.lifetime, request = 0, query_context = query_context, query = query,
        protocol = analysis and Contract.analysis_version or Contract.protocol_version, ai = analysis and analysis.ai}
    self.job = job
    local fields = {goal = goal, question = question}
    if query and query.route then fields.route_intent = query.intent end
    if analysis then
        job.compare, job.tracked, job.reads = analysis.compare == true, analysis.tracked, {}
        fields.compare, fields.previous_topic = job.compare, ""
        for index = #self.memory, 1, -1 do
            local item = self.memory[index]
            if item.goal == goal and SameScope(item.scope, scope) then
                fields.previous_topic = item.topic
                break
            end
        end
        if job.ai then
            fields.ai_context, fields.previous_topic = query_context, ""
            job.question = question
            if self.ai_memory and SameScope(self.ai_memory.scope, scope) then
                fields.ai_previous = self.ai_memory.reads
            else
                self.ai_memory = nil
            end
            if self.ai_followup and SameScope(self.ai_followup.scope, scope) then
                fields.ai_followup = self.ai_followup.messages
                job.followup = fields.ai_followup
            end
            self.ai_followup = nil
        end
    end
    self:Send(job, "start", fields)
end

function Bridge:Send(job, kind, fields)
    local encoded, body = pcall(self.json.encode, self:Message(job, kind, fields))
    if not encoded or #body > Contract.max_bytes then self:Fail(job); return end
    job.request = job.request + 1
    local serial = job.request
    job.waiting = true
    local ok = pcall(self.query, body, function(data, success, status)
        if self.job ~= job or job.request ~= serial or not job.waiting then return end
        job.waiting = false
        local view = self.current(job)
        if not view or self.clock() >= job.expires then self:Fail(job); return end
        if kind == "start" and status == 409 and not job.retry_at and not job.retried then
            job.retry_at, job.start_fields = self.clock() + .75, fields
            return
        end
        if not success or status ~= 200 or type(data) ~= "string" or #data > Contract.max_bytes then
            self:Fail(job)
            return
        end
        local valid, reply = pcall(self.json.decode, data)
        if not valid or type(reply) ~= "table" or reply.protocol_version ~= job.protocol
            or reply.mod_version ~= Current.mod_version or reply.content_rev ~= Current.content_rev
            or not SameScope(reply.scope, job.scope) or reply.request_id ~= job.id or reply.fact_rev ~= job.revision then
            self:Fail(job)
            return
        end
        self:Receive(job, reply, view)
    end, job.protocol)
    if not ok then self:Fail(job) end
end

function Bridge:Receive(job, reply, view)
    if reply.kind == "pending" then
        job.poll_at = self.clock() + .75
    elseif reply.kind == "draft" and job.ai and job.query and job.answer_cards and not job.draft then
        if not self:VerifyReads(job, reply.used_calls, view) then self:Fail(job, "facts_changed"); return end
        job.draft = true
        job.expires = self.clock() + AnswerEvidence.lifetime
        job.poll_at = self.clock() + .75
        self:PublishQuery(job, view, {mode = "model_analysis", analysis = true, answer_status = "draft"})
    elseif reply.kind == "clarify" and job.ai and not job.query then
        local pending = AIQuery.Pending({clarify = reply.text, options = reply.options, task = reply.task})
        if not pending then
            self:Fail(job)
            return
        end
        self.job = nil
        self.ai_memory = nil
        self:RememberClarification(job, pending)
        self.publish({fact = pending.clarify, mode = "model_analysis", analysis = true})
    elseif reply.kind == "tool_request" then
        local spec = type(reply.tool) == "string" and Contract.tools[reply.tool]
        local call_id = job.reads and ("read-" .. (#job.reads + 1)) or "lookup-1"
        if job.called or (job.reads and #job.reads >= 2) or not spec or spec.version ~= reply.tool_version or reply.call_id ~= call_id
            or type(reply.args) ~= "table" or reply.args.goal ~= job.goal or view.id ~= job.goal then
            self:Fail(job)
            return
        end
        if job.ai then
            local plan = reply.args.plan
            if job.query or reply.tool ~= "get_question_evidence" then self:Fail(job); return end
            job.query, job.ai_pending = AIQuery.Bind(plan, job.query_context)
            if not job.query then self:Fail(job); return end
            job.ai_reads = plan.reads
            view = self.current(job)
            if not view then self:Fail(job); return end
        end
        if job.query and job.query.route then
            local expected = not job.reads and "get_preconditions" or #job.reads == 0 and "get_progress"
                or job.query.intent == "materials" and "get_inventory" or "get_preconditions"
            if reply.tool ~= expected then self:Fail(job); return end
        end
        for key in pairs(reply.args) do
            if key ~= "goal" and not (job.ai and key == "plan") then self:Fail(job); return end
        end
        local result = self:Read(job, reply.tool, view)
        if not result then self:Fail(job); return end
        local submission = {call_id = reply.call_id, result = result}
        if job.ai then
            job.answer_cards = AnswerEvidence.Build(job.query, result)
            submission.answer_cards = job.answer_cards
        end
        if job.reads then
            job.reads[#job.reads + 1] = {id = call_id, tool = reply.tool, result = result}
            submission.observed_rev = view.revision
        else
            job.called = true
            if job.query then job.query_read = result end
        end
        self:Send(job, "tool_result", submission)
    elseif reply.kind == "answer" then
        if job.ai and (not job.query or reply.mode ~= "model_analysis") then self:Fail(job); return end
        local mode_ok = job.reads and ANALYSIS_MODES[reply.mode]
            or not job.reads and reply.mode == "mock"
        if not mode_ok or type(reply.fact) ~= "string" or #reply.fact > 1200
            or reply.fact:find("[%z\1-\31]") or type(reply.references) ~= "table" or #reply.references > 2 then
            self:Fail(job)
            return
        end
        local entry
        for index, reference in pairs(reply.references) do
            local resolved = self.resolve(reference)
            if (index ~= 1 and index ~= 2) or not resolved or (index == 2 and not reply.references[1]) then
                self:Fail(job)
                return
            end
            if index == 1 then entry = resolved end
        end
        if job.query then
            local expected = view.evidence.reference
            local route = job.query.route
            local final_read = job.reads and job.reads[route and 2 or 1]
            local observed = final_read and final_read.result or job.query_read
            local evidence = route and (job.reads and job.query.intent == "materials" and view.inventory
                or view.preconditions) or view.evidence
            local fact = job.query.parts and "" or route and view.evidence.progress.title or Query.TARGETS[job.goal].text
            local topic = route and job.query.intent or "query"
            if not Equal(observed, evidence) then self:Fail(job, "facts_changed"); return end
            if #reply.references > 1 or not Equal(reply.references[1], expected) or reply.fact ~= fact
                or reply.track_goal
                or not Query.ValidFocus(reply.focus, view.evidence) or (reply.focus and reply.mode ~= "model_analysis")
                or (job.reads and reply.topic ~= topic) then self:Fail(job); return end
        end
        local candidate, pages
        if reply.paragraphs ~= nil or reply.answer_fallback ~= nil then
            if not job.ai or reply.paragraphs ~= nil and reply.answer_fallback ~= nil
                or reply.answer_fallback ~= nil and not ANSWER_FALLBACKS[reply.answer_fallback] then
                self:Fail(job, "invalid_model_output")
                return
            end
            if reply.paragraphs ~= nil then
                local cards = job.draft and AnswerEvidence.Build(job.query, view.evidence)
                pages = cards and Equal(cards, job.answer_cards)
                    and AnswerEvidence.Render(reply.paragraphs, cards, PartReferences(view.evidence), self.resolve)
                if not pages then self:Fail(job, "invalid_evidence_reference"); return end
            end
        end
        if job.reads then
            if not OUTCOMES[reply.outcome] or not TOPICS[reply.topic]
                or not self:VerifyReads(job, reply.used_calls, view) then self:Fail(job, "facts_changed"); return end
            if reply.track_goal then
                if not self:CanPropose(job, reply.track_goal) then self:Fail(job); return end
                if reply.track_goal ~= job.tracked then
                    candidate = {job = job, goal = reply.track_goal, id = job.id .. "-track", expires = self.clock() + 30}
                end
            end
            self.memory[#self.memory + 1] = {scope = job.scope, goal = job.goal, topic = reply.topic}
            if #self.memory > 4 then table.remove(self.memory, 1) end
        end
        self.job = nil
        self.citation = entry and {entry = entry, job = job} or nil
        self.candidate = candidate
        local result = {fact = reply.fact, source = entry and entry.title, excerpt = entry and entry.body,
            analysis = job.reads ~= nil, mode = reply.mode, comparison = job.compare,
            candidate = candidate and {id = candidate.id, goal = candidate.goal}, pages = pages,
            answer_status = pages and "generated" or reply.answer_fallback and "fallback" or nil,
            answer_fallback = reply.answer_fallback}
        if job.query then
            result.focus = reply.focus
            self:PublishQuery(job, view, result)
        else
            self.publish(result)
        end
    else
        self:Fail(job)
    end
end

function Bridge:Read(job, tool, view)
    if tool == "get_route_summary" then
        return job.compare and self.routes and self.routes() or nil
    end
    return Contract.Read(tool, view)
end

function Bridge:VerifyReads(job, calls, view)
    if type(calls) ~= "table" or #calls ~= #job.reads or #calls == 0 then return false end
    for index, read in ipairs(job.reads) do
        if calls[index] ~= read.id or not Equal(read.result, self:Read(job, read.tool, view)) then return false end
    end
    return true
end

function Bridge:CanPropose(job, goal)
    if not job.compare or goal == job.goal or (goal ~= "journey_lunar" and goal ~= "journey_shadow") then return false end
    local first = job.reads[1]
    if not first or first.tool ~= "get_route_summary" then return false end
    local routes = first.result.routes
    local current = job.goal == "journey_lunar" and 1 or 2
    local other = routes[3 - current].state
    return routes[current].state == "complete" and (other == "active" or other == "robot_defeated" or other == "aftermath")
end

function Bridge:TakeCandidate(id, tracked)
    local candidate = self.candidate
    if not candidate or candidate.id ~= id then return end
    self.candidate = nil
    local job = candidate.job
    if job.tracked ~= tracked or self.clock() >= candidate.expires then return end
    local view = self.current(job)
    if not view then return end
    for _, read in ipairs(job.reads) do
        if not Equal(read.result, self:Read(job, read.tool, view)) then return end
    end
    return candidate.goal
end

function Bridge:Tick()
    local job = self.job
    if not job then return end
    local now = self.clock()
    if now >= job.expires or not self.current(job) then
        self:Fail(job)
    elseif not job.waiting and job.retry_at and now >= job.retry_at then
        job.retry_at, job.retried = nil, true
        self:Send(job, "start", job.start_fields)
    elseif not job.waiting and job.poll_at and now >= job.poll_at then
        job.poll_at = nil
        self:Send(job, "poll")
    end
end

function Bridge:Citation()
    local citation = self.citation
    if citation and self.current(citation.job, true) then return citation.entry end
end

return Bridge
