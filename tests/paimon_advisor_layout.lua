-- Instantiate the production screen with geometry-recording DST widget doubles.
table.insert(package.loaders, 1, function(name)
    local source = ReadLua(name)
    if source then return assert(loadstring(source, "@" .. name)) end
end)

local function utf8Characters(text)
    local chars = {}
    for char in text:gmatch("[%z\1-\127\194-\244][\128-\191]*") do chars[#chars + 1] = char end
    return chars
end
function string.utf8len(text) return #utf8Characters(text) end
function string.utf8sub(text, first, last) return table.concat(utf8Characters(text), "", first, last) end

ANCHOR_MIDDLE, ANCHOR_LEFT, ANCHOR_RIGHT, ANCHOR_TOP = 0, 1, 2, 3
SCALEMODE_PROPORTIONAL, SCALEMODE_FILLSCREEN = 1, 2
CONTROL_CANCEL, CONTROL_MENU_BACK, CONTROL_PAUSE = 1, 2, 3
CHATFONT = "bellefair"
local text_scale, now = 1, 2
function GetTime() return now end
local Math = {}
Math.__index = Math
function Math:AddChild(child)
    child.parent = self
    self.children[#self.children + 1] = child
    return child
end
function Math:SetPosition(x, y) self.x, self.y = x, y end
function Math:SetRegionSize(w, h) self.w, self.h = w, h end
Math.ForceImageSize = Math.SetRegionSize
function Math:SetSize(size, height)
    if height then self.w, self.h = size, height else self.size = size end
end
function Math:GetRegionSize()
    return self.w or MeasureDST(self.text or "", self.size * text_scale), self.h
end
function Math:SetString(value) self.text = value end
function Math:GetString() return self.text end
function Math:SetText(value)
    self.caption = value
    self.text:SetString(value)
end
function Math:SetTextSize(size) self.text_size = size end
function Math:SetOnClick(fn) self.onclick = fn end
function Math:SetEditing(editing) self.editing = editing end
function Math:Show() self.shown = true end
function Math:Hide() self.shown = false end
function Math:Enable() self.enabled = true end
function Math:Disable() self.enabled = false end
function Math:Select() self.selected = true end
function Math:Unselect() self.selected = false end
function Math:SetScale(scale) self.scale = scale end
for _, method in ipairs({
    "SetVAnchor", "SetHAnchor", "SetScaleMode", "SetTint", "SetClickable", "SetFont", "SetDisabledFont",
    "SetTextColour", "SetTextFocusColour", "SetTextSelectedColour", "SetTextDisabledColour",
    "SetImageNormalColour", "SetImageFocusColour", "SetImageSelectedColour", "SetImageDisabledColour",
    "SetColour", "SetAlpha", "SetHAlign", "SetVAlign", "EnableWordWrap", "SetTextLengthLimit", "StartUpdating",
    "OnDestroy", "OnControl",
}) do
    Math[method] = function() end
end
local function Widget(name)
    return setmetatable({name = name, children = {}, shown = true, enabled = true, x = 0, y = 0}, Math)
end
local Base = {
    _ctor = function(self, name)
        for key, value in pairs(Widget(name)) do self[key] = value end
    end,
    OnControl = Math.OnControl, OnDestroy = Math.OnDestroy,
}
function Class(base, ctor)
    local class = setmetatable({_base = base}, {__index = Math})
    class.__index = class
    return setmetatable(class, {
        __index = Math,
        __call = function(_, ...)
            local screen = setmetatable({}, class)
            ctor(screen, ...)
            return screen
        end,
    })
end
package.loaded["widgets/screen"] = Base
package.loaded["widgets/widget"] = Widget
package.loaded["widgets/image"] = function(_, name) return Widget(name) end
package.loaded["widgets/imagebutton"] = function(_, name)
    local button = Widget(name)
    button.text = Widget("button label")
    return button
end
local function Text(_, size, value)
    local widget = Widget("text")
    widget.size, widget.text = size, value
    return widget
end
package.loaded["widgets/text"], package.loaded["widgets/textedit"] = Text, Text
local calls, messages = {}, {}
package.loaded.json = {
    encode = function(value)
        messages[#messages + 1] = value
        return tostring(#messages)
    end,
    decode = function(key) return messages[tonumber(key)] end,
}
local Advisor = require("paimon/advisor")
Advisor.Request = function(...) calls[#calls + 1] = {...} end
local Screen = require("screens/lumine_advisor_screen")
local Rules = require("paimon/advisor_rules")
local Journey = require("paimon/advisor_journey")
local Reading = require("widgets/lumine_advisor_reading")

local function AssertCall(action, argument)
    assert(calls[#calls][1] == action and calls[#calls][3] == argument, "RPC mismatch: " .. action)
end

local function AssertControls(controls)
    for i, a in ipairs(controls) do
        if a.shown and a.parent.shown then
            assert(a.x - a.w/2 >= -513 and a.x + a.w/2 <= 513, "outside content: " .. (a.caption or a.name))
            if a.text_size then
                assert(MeasureDST(a.caption, a.text_size * text_scale) <= a.w, "button label too long: " .. a.caption)
            end
            for j = i + 1, #controls do
                local b = controls[j]
                if b.shown and b.parent.shown then
                    assert(math.abs(a.x - b.x) >= (a.w + b.w)/2 or math.abs(a.y - b.y) >= (a.h + b.h)/2,
                        "overlap: " .. (a.caption or a.name) .. " / " .. (b.caption or b.name))
                end
            end
        end
    end
end

local function AssertTextFits(widget, label)
    local font = widget.size * text_scale
    local lines = Reading.Wrap(widget.text, widget.w, function(line) return MeasureDST(line, font) end)
    assert(#lines * font <= widget.h + 1, label .. " needs " .. #lines .. " lines: " .. widget.text)
end

local owner = {IsValid = function() return true end, HasTag = function() return false end}
local longest, pages_at_max, viewports = 0, 0, 0
for _, scale in ipairs({1, 1.10}) do
    text_scale = scale
    local parts = {
        {id = "tool", name = "旅人折叠工具", held = 1, carried = 0, usable = 0, required = 1},
        {id = "axe", name = "多用斧镐", held = 0, carried = 1, usable = 1, required = 1},
        {id = "saw", name = "月光玻璃锯片", held = 0, carried = 0, usable = 1, required = 1, camp = 2},
        {id = "fuel", name = "噩梦燃料", held = 0, carried = 0, usable = 0, required = 8, declared = 5, can_declare = true},
        {id = "other", name = "化石碎片", held = 0, carried = 1, usable = 1, required = 8, can_declare = true,
            camp = 12, declared = 55, last_day = 188, last_seen = 9},
    }
    local view = {id = "upgrade", title = Rules.GOALS.upgrade.title, revision = 1, goal = "upgrade", paused = true,
        camp = "verified", step = "technology", point = true, guide = "crafted",
        facts = {recipe = "refined", name = Rules.GOALS.upgrade.title, station = "炼金引擎", ingredients = parts},
        craft = {parents = {{recipe = "basic", name = "旅人折叠工具", ingredients = {parts[2]}}}}}
    local screen = Screen(owner, "layout", view)
    local root = screen.input.parent
    local controls = {screen.close, screen.track, screen.pause, screen.guide, screen.point, screen.quiet, screen.recipe_button,
        screen.previous_page, screen.next_page, screen.query_more, screen.source_button, screen.analysis_track,
        screen.amount, screen.confirm_amount, screen.cancel_amount, screen.input, screen.send, screen.analyze, screen.prepare, screen.handbook,
        screen.agent, screen.memory,
        screen.suggestion_open, screen.suggestion_skip}
    for _, tab in pairs(screen.tabs) do controls[#controls + 1] = tab end
    for _, b in pairs(screen.memory_buttons) do controls[#controls + 1] = b end
    for _, row in ipairs(screen.ingredients) do controls[#controls + 1] = row.button end
    local paper = root.children[1]
    for _, dimensions in ipairs({{1280,720}, {1024,576}, {1024,768}, {1920,1200}, {2560,1080}}) do
        local factor = root.scale * math.min(dimensions[1] / 1280, dimensions[2] / 720)
        assert(paper.w * factor < dimensions[1] and paper.h * factor < dimensions[2], "sheet outside viewport")
        viewports = viewports + 1
    end
    assert(#Rules.ORDER == 6 and #Journey.ORDER == 2 and screen.tabs.upgrade.selected)
    assert(screen.goal.text == "精制旅人折叠工具" and screen.step.text:find("炼金引擎", 1, true))
    assert(screen.status.text:find("已暂停", 1, true) and screen.pause.caption == "恢复目标")
    assert(screen.ingredients[1].count.text == "0 / 1" and screen.ingredients[1].equipped.text == "1")
    assert(screen.ingredients[1].stock.text == "随身 0" and screen.ingredients[3].count.text == "1 / 1")
    assert(screen.ingredients[5].stock.text == "随身 1 · 营地 12 · 自报 55 · 第188天营地 9")
    AssertTextFits(screen.ingredients[5].stock, "material origins")
    AssertTextFits(screen.material_title, "recipe name")
    AssertTextFits(screen.step, "workshop")
    AssertControls(controls)
    screen.recipe_button.onclick()
    assert(screen.material_title.text == "材料 · 旅人折叠工具")
    screen.recipe_button.onclick()
    parts[5].declared = nil
    screen.ingredients[5].button.onclick()
    assert(screen.amount_box.shown and screen.amount.editing and screen.suggest_question.shown)
    AssertControls(controls)
    screen.amount:SetString("3")
    screen.amount.OnTextEntered()
    AssertCall("declare", "other")
    assert(calls[#calls][4] == 3 and not screen.amount_box.shown)

    view.analysis_available = true
    screen:Receive("view", view)
    screen.input:SetString("暗影主线下一步 " .. string.rep("顺便看一下营地的化石碎片还缺多少", 6))
    screen.input.OnTextEntered()
    assert(calls[#calls][1] == "analyze" and screen.busy and screen.mode_label.text == "正在核实")
    AssertControls(controls)

    local route = {id = "journey_shadow", goal = "journey_shadow", title = Rules.GOALS.journey_shadow.title,
        facts = {ingredients = parts}, guide = "weaver", analysis_available = true, camp = "other_shard",
        journey = {title = "准备并击败远古织影者", statuses = {"remote", "active"},
            previous = {day = 14, title = "从档案馆进入圣所并取得钥石"},
            text = "大门未插钥匙。随身缺远古钥匙 ×1。按新骨架计，随身缺化石碎片 ×7，可从营地取回 ×7。随身缺暗影中庭 ×1。正确骨架待核实。夜间判定待核实。织影者状态待核实。",
            opportunity = {id = "light", text = "下洞前备好可用的随身照明。"}}}
    local long = string.rep("远古织影者需要在洞穴暗影中庭核实大门、骨架与夜间状态。", 24)
    local clarification = "你还想查哪一位首领的出没地点？"
    local draft = {query_answer = {pages = {
        {text = long, source = "远古织影者资料", part = 1},
        {text = "这条历史记录来自地表。", source = "地表裂隙手册", part = 2},
    }, clarify = clarification}, answer_status = "draft"}
    screen:Receive("view", route)
    assert(screen.tabs.journey_shadow.selected and screen.quiet.shown and screen.suggestion_open.shown)
    AssertTextFits(screen.progress, "route evidence")
    AssertTextFits(screen.step, "long summoning conditions")
    screen:Receive("bridge", draft)
    assert(screen.mode_label.text == "已核实 · 正在组织答复" and #screen.reading >= 4)
    AssertControls(controls)
    local collected = {}
    for index = 1, #screen.reading do
        assert(screen.page_label.text == index .. " / " .. #screen.reading)
        local page = screen.reading[index]
        for _, line in ipairs(page.lines) do
            local width = MeasureDST(line, 21 * scale)
            longest = math.max(longest, width)
            assert(width <= screen.answer_lines[1].w, "answer line outside panel")
            if page.part == 1 then collected[#collected + 1] = line end
        end
        screen.source_button.onclick()
        AssertCall("bridge_source", tostring(page.part))
        if screen.next_page.enabled then screen.next_page.onclick() end
    end
    assert(table.concat(collected) == long .. clarification)
    assert(not screen.next_page.enabled and screen.previous_page.enabled)
    pages_at_max = math.max(pages_at_max, #screen.reading)
    screen.previous_page.onclick()
    assert(screen.reading[screen.reading_page].part == 1)

    screen:Receive("bridge", {query_answer = {text = "已核实当前背包。", detail = long}, answer_status = "generated",
        candidate = {id = 6, goal = "journey_lunar"}, source = "随身材料"})
    assert(screen.query_more.shown and screen.analysis_track.shown and not screen.next_page.shown)
    screen.query_more.onclick()
    assert(screen.query_more.caption == "返回答复" and screen.next_page.shown)
    AssertControls(controls)
    local count = #calls
    screen.analysis_track.onclick()
    assert(#calls == count and screen.track_note.text:find("月亮主线", 1, true))
    screen.analysis_track.onclick()
    AssertCall("analysis_track", 6)

    screen:Receive("bridge", {query_answer = {text = "回地表核实月亮裂隙。"}, answer_status = "fallback",
        answer_fallback = "facts_changed"})
    assert(screen.mode_label.text == "状态有变 · 已重新核实" and not screen.source_button.shown)
    screen:Receive("bridge", {ai_unavailable = true})
    assert(screen.mode_label.text == "AI 暂不可用")
    screen:Receive("bridge", {mode = "model_analysis", fact = clarification})
    assert(#screen.reading == 1 and not screen.source_button.shown and screen.answer_lines[1].text == clarification)
    screen:Receive("answer", {view = route, text = long})
    assert(#screen.reading >= 3 and not screen.query_more.shown and not screen.source_button.shown)
    local raw_answer = {}
    for _, page in ipairs(screen.reading) do
        for _, line in ipairs(page.lines) do raw_answer[#raw_answer + 1] = line end
    end
    assert(table.concat(raw_answer) == long)
    assert(screen.prepare.shown)
    screen.prepare.onclick()
    AssertCall("prepare", "stalker_atrium")
    local seq = screen.active_seq
    screen:Receive("bridge", {preparation = "ready", request_seq = seq, fact = "计划可查看",
        candidate = {id = "plan1", goal = "journey_shadow", preparation = true}})
    assert(screen.active_seq == seq and screen.analysis_track.shown)
    AssertControls(controls)
    screen.analysis_track.onclick()
    assert(screen.confirm_track)
    screen.analysis_track.onclick()
    AssertCall("prepare_confirm", "plan1")
    screen:Receive("bridge", {preparation = "approved", request_seq = seq, fact = "已确认追踪暗影主线。"})
    assert(not screen.busy and not screen.active_seq and not screen.analysis_track.shown)
    now = now + 2
    screen.input:SetString("普通巨鹿怎么出现？")
    screen.handbook.onclick()
    AssertCall("handbook", "普通巨鹿怎么出现？")
    assert(screen.busy and screen.handbook.shown)
    screen:Receive("bridge", {handbook = "AI 手册答复", request_seq = screen.active_seq,
        query_answer = {pages = {{source = "独眼巨鹿", text = "冬季地表。", part = 1}}}})
    assert(screen.source_button.shown and screen.mode_label.text == "AI 手册答复")
    screen.source_button.onclick()
    AssertCall("bridge_source", "1")
    now = now + 2
    screen.input:SetString("查一下化石碎片")
    screen.agent.onclick()
    AssertCall("agent", "查一下化石碎片")
    assert(screen.busy and not screen.agent.enabled and not screen.memory.enabled)
    local current = screen.active_seq
    screen:Receive("bridge", {request_seq=current-1, agent="旧结果", fact="已过期"})
    assert(screen.busy)
    screen:Receive("bridge", {request_seq=current, agent="AI 智能问答", query_answer={
        pages={{text=long, source="召唤远古织影者", part=1}}}})
    assert(not screen.busy and screen.mode_label.text == "AI 智能问答" and screen.source_button.shown)
    screen.memory.onclick()
    AssertCall("agent_memory", "show")
    screen:Receive("agent_memory", {text="目标：未保存 · 偏好：默认"})
    AssertControls(controls)
    screen.memory_buttons.save.onclick()
    AssertCall("agent_memory", "save")
    assert(calls[#calls][4] == 1)
    screen:Receive("agent_memory", {confirm=true,text="确认记住本页？"})
    AssertControls(controls)
    screen.memory_buttons.confirm.onclick()
    AssertCall("agent_memory", "confirm")
    screen.memory_buttons.back.onclick()
    route.recorded = true
    screen:Receive("view", route)
    assert(screen.status.text:find("已完成", 1, true) and not screen.track.enabled)
    local boss = {
        id = "dragonfly_record", title = "龙蝇战后收录", boss = "dragonfly", defeated = true,
        participated = true, recorded = true, facts = {ingredients = {}},
    }
    screen:Receive("view", boss)
    assert(screen.tabs.dragonfly_record.selected and screen.progress.text:find("手册收录 完成", 1, true))
    assert(not screen.quiet.shown and not screen.recipe_button.shown)
    screen:Receive("view", route)
    screen:Receive("notice", {text = "这次没有收到回复。你仍可查看实时目标。"})
    assert(screen.answer_lines[1].text:find("没有收到回复", 1, true))
    route.analysis_available = false
    screen:Receive("view", route)
    now = now + 2
    screen.input:SetString("现在该做什么")
    screen.input.OnTextEntered()
    AssertCall("ask", "现在该做什么")
    assert(screen.default_focus == screen.input and not screen.analyze.shown and not screen.handbook.shown
        and not screen.agent.shown and not screen.memory.shown)
    TheFrontEnd = {PopScreen = function(_, popup) assert(popup == screen) end}
    assert(screen:OnControl(CONTROL_CANCEL, false) and screen.closed)
end

-- Exercise the actual first RPC response, including the client update handler.
local view = {id = "upgrade", title = "工具升级", analysis_available = true, facts = {}}
local state = {session = "rpc", serial = 1, context = view.id, question_view = view,
    View = function() return view end, SetContext = function() end}
owner.components, owner.HUD, owner.userid = {lumineadvisor = state}, {}, "solo"
function owner:HasTag(tag) return tag == "lumine" end
function owner:HasAnyTag() return false end
function state:EndSession() self.bridge:Reset(); self.session = nil end
local options = {ai_planner = true, bridge_enabled = true}
local server, client, first, callback
local game = {ThePlayer = owner, AllPlayers = {owner}, GetTime = GetTime,
    TheSim = {QueryServer = function(_, _, cb) callback = cb end}}
Advisor.Install(game, {
    AddPlayerPostInit = function() end,
    AddModRPCHandler = function(_, _, fn) server = fn end,
    AddClientModRPCHandler = function(_, name, fn) if name == "update" then client = fn end end,
    GetClientModRPC = function() end, GetModRPC = function() end,
    SendModRPCToServer = function(_, ...) server(owner, ...) end,
    SendModRPCToClient = function(_, _, session, kind, body)
        if kind == "answer" then first = messages[tonumber(body)] end
        client(session, kind, body)
    end,
}, options)
local screen = Screen(owner, state.session, view)
TheFrontEnd = {PopScreen = function(_, popup) assert(popup == screen) end}
local function Ask(ai)
    now = now + 2
    screen.input:SetString("请帮我看看")
    screen:Submit(ai)
end
Ask(true)
assert(screen.busy and screen.mode_label.text == "AI 分析中", "AI first response: " .. screen.mode_label.text)
assert(first.answer_status == "planning")
now = now + 6
screen:OnUpdate()
assert(screen.busy and screen.request_expiry > now)
local old, late = first.request_seq, callback
Ask(true)
assert(first.request_seq ~= old)
late("", false, 0)
screen:Receive("bridge", {request_seq = old, ai_unavailable = true})
assert(screen.busy)
now = now + 13
state.bridge:Tick()
assert(not screen.busy and screen.mode_label.text == "AI 暂不可用")
Ask(true)
now = now + 15
screen:OnUpdate()
assert(not screen.busy and screen.mode_label.text == "AI 暂不可用")
Ask(true)
screen:Receive("bridge", {request_seq = first.request_seq, answer_status = "generated",
    query_answer = {text = "已核实库存。"}})
assert(not screen.busy and not screen.request_expiry and screen.mode_label.text == "AI 答复 · 已核实")
Ask(true)
local active = first.request_seq
screen:Receive("bridge", {request_seq = active, answer_status = "draft", query_answer = {text = "已核实背包。"}})
assert(not screen.busy and screen.mode_label.text == "已核实 · 正在组织答复")
now = now + 11
screen:OnUpdate()
assert(screen.mode_label.text == "AI 整理未完成 · 本机核实" and screen.answer_lines[1].text == "已核实背包。")
screen:Receive("bridge", {request_seq = active, answer_status = "generated", query_answer = {text = "迟到"}})
assert(screen.answer_lines[1].text == "已核实背包。")
Ask(true)
late = callback
Ask(false)
late("", false, 0)
assert(not screen.busy and screen.mode_label.text == "离线问答")
options.bridge_enabled = false
Ask(true)
assert(not screen.busy and screen.mode_label.text == "AI 暂不可用")
options.bridge_enabled = true
Ask(true)
late = callback
screen:Close()
screen:OnDestroy()
late("", false, 0)
assert(not state.bridge.job and not owner._lumine_advisor_screen)

return {
    result = "pass", viewport_and_text_scale_pairs = viewports,
    ai_rpc_wait = "planning, replacement, timeout, draft, generated, offline, unavailable, close",
    maximum_answer_pages = pages_at_max, answer_width = 466,
    widest_answer_line = math.floor(longest * 10) / 10,
    geometry = "Production Lua screen, DST widget doubles, installed Bellefair/Noto glyph advances",
}
