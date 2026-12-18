local Screen = require("widgets/screen")
local Widget = require("widgets/widget")
local Image = require("widgets/image")
local Text = require("widgets/text")
local TextEdit = require("widgets/textedit")
local Advisor = require("paimon/advisor")
local Contract = require("paimon/bridge_contract")
local Rules = require("paimon/advisor_rules")
local Journey = require("paimon/advisor_journey")
local Book = require("journey/book_style")
local Reading = require("widgets/lumine_advisor_reading")

local INK = Book.ink
local WARM = {.81, .61, .34, 1}
local ANSWER_WIDTH, ANSWER_ROWS, ANSWER_FONT = 466, 9, 21
-- Leave time for the server's periodic bridge tick and the return RPC.
local RPC_GRACE = 2
local STEPS = {
    unknown = "找不到当前版本的配方。", ineligible = "当前角色无法学习该配方。",
    technology = "先满足配方的科技条件。", equipped = "把装备栏中的材料卸回背包，再查看缺项。",
    materials = "还缺可用于制作的材料。", ready = "材料和制作条件已经满足，可去制作栏。",
    owned = "已经持有成品。制作记录会在你实际制作后更新。", complete = "目标已完成。",
    light = "准备可用的照明。火把配方列在下方。", wait_for_dawn = "保持照明，等到天亮。",
    ready_for_night = "已有照明。入夜前记得点亮光源。",
    supplies = "带一份角色可以食用的补给。", enter_cave = "准备好后从洞穴入口下洞。",
    find_cave = "寻找地表的洞穴入口。", reach_ruins = "前往已确认的远古祭坛。",
    find_ruins = "在地下寻找遗迹地形与远古祭坛。",
    retrieve_camp = "材料在基地，取到身上后再继续。",
    retrieve_declared = "已按你的标记保留这份材料。拿到手上后再继续。",
    other_recording = "派蒙正在记录另一件证物，请稍后交付。",
    return_full = "派蒙还有证物待返还。先给她的背包腾出位置。",
}
local EVIDENCE_STEPS = {
    submit_evidence = "把%s拿在手上，交给派蒙记录。",
    find_evidence = "身上和营地都没有%s。检查营地外的存放点，或查看掉落来源。",
    retrieve_declared = "已采用你的设定。取回%s后交给派蒙记录。",
    recording = "派蒙正在记录%s，等记录结束即可。",
}
local CAMP = {none = "未建造营地标记", verified = "已核实基地库存", other_shard = "基地位于另一分片", registered = "营地已登记"}
local ROUTE_STATUS = {complete = "已通关", active = "进行中", remote = "待核实",
    aftermath = "机体已击败", robot_defeated = "机体已击败"}
local ANALYSIS_LABEL = {mock_analysis = "模拟分析", model_analysis = "模型规划",
    rule_analysis = "规则分析", rule_fallback = "模型回退 · 规则分析"}
local SOURCE = {
    cave = "洞穴探索记录", journal = "个人旅行手册", moonstorm = "原版月亮风暴",
    champion_tracker = "原版天体英雄记录", rift_enabled = "原版月亮裂隙已启用",
    mutation_tracker = "原版变异调查", arena = "原版竞技场状态", active_scion = "竞技场战斗阶段",
    discovered_gate = "中庭实地记录", gate_repaired = "原版大门已修复",
    vault_key_socketed = "钥石已插入", ritual_active = "原版祭品已齐", inventory = "随身物品",
    offerings_ready = "仪式圆圈与随身祭品",
    awaiting_eye = "原版战场收尾阶段", wagboss_tracker = "原版瓦器人首通记录",
    charlie_tracker = "原版暗影终局记录", shadow_final_event = "原版暗影终局结算",
}

local function Label(root, label, size, x, y, width, height, colour, align)
    local text = Book.Paragraph(root, size, label, x - width / 2, y + height / 2,
        width, height, colour)
    text:SetVAlign(ANCHOR_MIDDLE)
    if align then text:SetHAlign(align) end
    return text
end

local function Button(root, label, x, y, width, fn, height, role)
    local button = Book.Button(root, label, x, y, width, fn, height or 32, false, role)
    if role == "warm" then
        button:SetImageNormalColour(WARM)
        button:SetImageFocusColour(.91, .73, .47, 1)
    end
    return button
end

local function Enable(button, enabled)
    if enabled then button:Enable() else button:Disable() end
end

local function Visible(widget, visible)
    if visible then widget:Show() else widget:Hide() end
end

local function Edit(root, x, y, width, limit, entered)
    Book.Fill(root, x, y, width, 38, Book.rule)
    Book.Fill(root, x, y, width - 2, 36, {.99, .95, .84, 1})
    local edit = root:AddChild(TextEdit(CHATFONT, 21, "", INK))
    edit:SetPosition(x, y)
    edit:SetRegionSize(width - 18, 35)
    edit:SetHAlign(ANCHOR_LEFT)
    edit:SetTextLengthLimit(limit)
    edit.OnTextEntered = entered
    return edit
end

local AdvisorScreen = Class(Screen, function(self, owner, session, view)
    Screen._ctor(self, "LumineAdvisor")
    self.owner, self.session, self.view = owner, session, view
    self.is_popup = true
    local shade = self:AddChild(Image("images/global.xml", "square.tex"))
    shade:SetVAnchor(ANCHOR_MIDDLE)
    shade:SetHAnchor(ANCHOR_MIDDLE)
    shade:SetScaleMode(SCALEMODE_FILLSCREEN)
    shade:SetTint(0, 0, 0, .55)
    local root = self:AddChild(Widget("LumineAdvisorContent"))
    root:SetVAnchor(ANCHOR_MIDDLE)
    root:SetHAnchor(ANCHOR_MIDDLE)
    root:SetScaleMode(SCALEMODE_PROPORTIONAL)
    root:SetScale(.94)
    Book.Fill(root, 0, 0, 1128, 704, {.31, .22, .15, 1})
    Book.Image(root, Book.paper, "scrap_square.tex", 0, 0, 1120, 696)
    Book.Fill(root, 0, 0, 1054, 658, {1, .95, .83, .20})
    Label(root, "派蒙旅途向导", 33, -294, 291, 430, 42)
    self.close = Button(root, "关闭", 478, 291, 62, function() self:Close() end, 30)
    Label(root, "主线", 16, -387, 253, 244, 22, Book.muted)
    Label(root, "准备与收录", 16, 133, 253, 762, 22, Book.muted)
    self.tabs = {}
    local function Tab(id, x, width)
        self.tabs[id] = Button(root, Rules.GOALS[id].tab, x, 224, width, function()
            self:Request("preview", id)
        end, 34, "tab")
        self.tabs[id]:SetTextSize(19)
    end
    for index, id in ipairs(Journey.ORDER) do Tab(id, -453 + (index - 1) * 124, 116) end
    for index, id in ipairs(Rules.ORDER) do Tab(id, -195 + (index - 1) * 128, 116) end
    Book.Fill(root, -259, 224, 1, 28, Book.rule)
    Book.Fill(root, 0, 198, 1020, 2, Book.rule)
    Book.Fill(root, 0, -72, 1, 512, Book.rule)

    Label(root, "旅途目标", 24, -388, 171, 244, 30, Book.accent)
    self.goal = Label(root, "", 27, -263, 133, 494, 34)
    self.status = Label(root, "", 18, -263, 100, 494, 24)
    self.progress = Book.Paragraph(root, 18, "", -510, 86, 494, 42, Book.muted)
    Book.Fill(root, -263, -6, 494, 94, Book.wash)
    Book.Fill(root, -509, -6, 2, 94, Book.accent)
    self.step = Book.Paragraph(root, 20, "", -498, 37, 470, 88)
    self.material_title = Label(root, "", 19, -376, -68, 268, 25, Book.accent)
    self.camp = Label(root, "", 16, -178, -68, 128, 25, Book.muted, ANCHOR_RIGHT)
    self.material_header = Label(root, "", 16, -223, -92, 115, 22, Book.muted, ANCHOR_MIDDLE)
    self.equipped_header = Label(root, "装备中", 16, -130, -92, 66, 22, Book.muted, ANCHOR_MIDDLE)
    self.item_header = Label(root, "物品", 16, -407, -92, 202, 22, Book.muted)
    self.table_rule = Book.Fill(root, -263, -106, 494, 1, Book.rule)
    self.no_ingredients = Label(root, "此步骤暂无材料清单。", 18, -267, -112, 482, 26, Book.muted)
    self.ingredients = {}
    for index = 1, 5 do
        local y = -124 - (index - 1) * 34
        local row = {
            rule = Book.Fill(root, -263, y - 18, 494, 1, Book.rule),
            label = Label(root, "", 19, -400, y + 8, 220, 22),
            count = Label(root, "", 20, -223, y + 8, 108, 27, INK, ANCHOR_MIDDLE),
            equipped = Label(root, "", 19, -130, y + 8, 66, 27, INK, ANCHOR_MIDDLE),
            stock = Label(root, "", 16, -312, y - 9, 396, 18, Book.muted),
        }
        row.button = Button(root, "设定已有", -59, y, 82, function() self:Declare(row.part) end, 26)
        row.button:SetTextSize(16)
        self.ingredients[index] = row
    end

    self.suggestion = Label(root, "", 18, -347, -295, 326, 34)
    self.suggestion_open = Button(root, "查看", -145, -295, 66, function()
        self:Request("opportunity", self.view.journey.opportunity.id)
    end, 28)
    self.suggestion_skip = Button(root, "不再提示", -60, -295, 86, function()
        self:Request("dismiss", self.view.journey.opportunity.id)
    end, 28)
    self.track = Button(root, "设为目标", -464, -329, 94, function() self:Request("track", self.view.id) end, 30, "warm")
    self.pause = Button(root, "暂停目标", -364, -329, 94, function()
        self:Request("pause", self.view.paused and "off" or "on")
    end, 30, "warm")
    self.guide = Button(root, "查看指南", -264, -329, 94, function() self:Request("guide") end, 30)
    self.point = Button(root, "标记位置", -164, -329, 94, function() self:Request("point") end, 30)
    self.quiet = Button(root, "静音建议", -64, -329, 94, function()
        self:Request("quiet", self.view.journey.quiet and "off" or "on")
    end, 30)
    self.recipe_button = Button(root, "上一级配方", -64, -68, 92, function() self:CycleRecipe() end, 26)
    self.recipe_button:SetTextSize(16)

    Label(root, "问派蒙", 24, 126, 171, 210, 30, Book.accent)
    self.mode_label = Label(root, "", 18, 360, 171, 298, 26, Book.muted, ANCHOR_RIGHT)
    self.thread = Book.Paragraph(root, 18, "", 18, 145, 492, 65, Book.muted)
    self.thread:EnableWordWrap(false)
    Book.Fill(root, 264, -40, 492, 242, Book.rule)
    Book.Fill(root, 264, -40, 490, 240, {.995, .954, .854, .78})
    self.measure = Book.Label(root, ANSWER_FONT, "", 0, 0)
    self.measure:SetAlpha(0)
    self.answer_lines = {}
    for index = 1, ANSWER_ROWS do
        self.answer_lines[index] = Label(root, "", ANSWER_FONT, 264, 61 - (index - 1) * 25,
            ANSWER_WIDTH, 25)
        self.answer_lines[index]:EnableWordWrap(false)
    end
    self.suggest_question = Label(root, "可问「月亮主线下一步」或「精制旅人折叠工具还缺什么」。",
        21, 264, 36, ANSWER_WIDTH, 72, Book.muted)
    self.previous_page = Button(root, "上一页", 57, -181, 78, function() self:ShowReading(self.reading_page - 1) end, 28)
    self.page_label = Label(root, "", 17, 127, -181, 58, 25, Book.muted, ANCHOR_MIDDLE)
    self.next_page = Button(root, "下一页", 197, -181, 78, function() self:ShowReading(self.reading_page + 1) end, 28)
    self.query_more = Button(root, "查看详情", 307, -181, 116, function()
        self.query_detail = not self.query_detail
        self:ShowQueryAnswer()
        self:Render()
    end, 28)
    self.source_button = Button(root, "打开出处", 453, -181, 114, function()
        local page = self.reading[self.reading_page]
        self:Request("bridge_source", page and page.part and tostring(page.part) or nil)
    end, 28)
    self.track_note = Label(root, "", 17, 193, -220, 350, 42, Book.muted)
    self.analysis_track = Button(root, "查看追踪建议", 445, -220, 130, function()
        if not self.candidate then return end
        if self.confirm_track then
            if self.candidate.preparation then
                self.busy, self.phase, self.request_expiry = true, "confirming", GetTime() + 8
                self:Request("prepare_confirm", self.candidate.id)
            else
                self:Request("analysis_track", self.candidate.id)
            end
            self.candidate, self.confirm_track = nil, nil
        else
            self.confirm_track = true
        end
        self:Render()
    end, 28)

    self.input = Edit(root, 264, -263, 492, 180, function()
        self:Submit(self.view and self.view.analysis_available == true)
    end)
    self.send = Button(root, "问派蒙", 454, -313, 89, function() self:Submit() end, 33, "warm")
    self.analyze = Button(root, "AI 分析", 361, -313, 80, function() self:Submit(true) end, 33)
    self.handbook = Button(root, "查手册", 187, -313, 68, function() self:Submit(false, true) end, 33)
    self.agent = Button(root, "智能问答", 460, -313, 100, function() self:Submit(true, false, true) end, 33, "warm")
    for _, b in ipairs({self.send, self.handbook, self.analyze, self.agent}) do b:SetTextSize(17) end
    self.prepare = Button(root, "织影者准备计划", 82, -313, 130, function()
        if self.closed or self.busy or self.view.id ~= "journey_shadow" or not self.view.analysis_available then return end
        self.candidate, self.confirm_track, self.candidate_expiry = nil, nil, nil
        self.query_answer, self.query_detail, self.query_source, self.query_mode = nil, nil, nil, nil
        self.question_seq = (self.question_seq or 0) + 1
        self.active_seq = self.question_seq
        self.busy, self.phase, self.request_expiry = true, "preparing", GetTime() + 22
        self.thread:SetString("远古织影者 · 准备计划")
        self:SetAnswer("正在核实召唤现场与随身物资，有缺口时可补查营地。")
        self:Render()
        self:Request("prepare", "stalker_atrium", nil, self.active_seq)
    end, 33)
    self.prepare:SetTextSize(16)
    self.memory = Button(root, "记忆", 461, -220, 98, function()
        if self.memory_open then self.memory_open = nil; self.memory_box:Hide(); return end
        self:Request("agent_memory", "show")
    end, 28)
    self.memory_box = root:AddChild(Widget("AdvisorMemory"))
    Book.Fill(self.memory_box, 264, -40, 490, 240, {.995, .954, .854, 1})
    self.memory_text = Label(self.memory_box, "", 19, 264, 33, 460, 72)
    self.memory_buttons = {}
    local function Choice(id, title, x, y)
        local b = Button(self.memory_box, title, x, y, 135, function()
            if id == "back" then self.memory_open = nil; self.memory_box:Hide(); return end
            local page = self.reading[self.reading_page]
            self:Request("agent_memory", id, page and page.part or 0)
        end, 32, id == "confirm" and "warm" or nil)
        b:SetTextSize(18)
        self.memory_buttons[id] = b
    end
    Choice("save", "记住本页", 111, -32)
    Choice("brief", "简洁答复", 264, -32)
    Choice("detailed", "详细答复", 417, -32)
    Choice("forget", "忘记目标", 111, -85)
    Choice("clear", "清空记忆", 264, -85)
    Choice("confirm", "确认更改", 264, -85)
    Choice("back", "返回", 417, -85)
    self.memory_box:Hide()
    self.amount_box = root:AddChild(Widget("AdvisorAmount"))
    Book.Fill(self.amount_box, -263, -326, 494, 39, {.97, .90, .75, 1})
    self.amount_note = Label(self.amount_box, "", 17, -389, -326, 238, 36)
    self.amount = Edit(self.amount_box, -231, -326, 60, 3, function() self:ConfirmAmount() end)
    self.confirm_amount = Button(self.amount_box, "确认数量", -147, -326, 94, function() self:ConfirmAmount() end, 29)
    self.cancel_amount = Button(self.amount_box, "取消", -57, -326, 73, function() self:CancelAmount() end, 29)

    self.reading = {}
    self.default_focus = self.input
    owner._lumine_advisor_screen = self
    self:StartUpdating()
    self:Render()
end)

function AdvisorScreen:Request(action, argument, amount, request_seq)
    Advisor.Request(action, self.session, argument, amount, self.view.revision, request_seq)
end

function AdvisorScreen:MaterialRecipe()
    local parents = self.view.craft and self.view.craft.parents or {}
    for index, recipe in ipairs(parents) do
        if recipe.recipe == self.supply_recipe then return recipe, index end
    end
    return self.view.facts, #parents + 1
end

function AdvisorScreen:CycleRecipe()
    local _, index = self:MaterialRecipe()
    local parent = self.view.craft.parents[index - 1]
    self.supply_recipe = parent and parent.recipe or nil
    if self.edit_part then self:CancelAmount() else self:Render() end
end

function AdvisorScreen:Declare(part)
    if part.declared then
        self:Request("declare", part.id, 0)
    elseif part.required == 1 then
        self:Request("declare", part.id, 1)
    else
        self.edit_part = part.id
        self.amount:SetString(tostring(part.required))
        self.amount_note:SetString("输入确认能取得的" .. part.name .. "总量。")
        self:Render()
        self.amount:SetEditing(true)
    end
end

function AdvisorScreen:CancelAmount()
    self.edit_part = nil
    self.amount:SetEditing(false)
    self:Render()
end

function AdvisorScreen:ConfirmAmount()
    local text = self.amount:GetString()
    local amount = text and text:match("^%d+$") and tonumber(text)
    if not amount or amount < 1 or amount > Rules.MAX_DECLARATION then
        self.amount_note:SetString("请输入 1 到 " .. Rules.MAX_DECLARATION .. " 的整数。")
        return
    end
    local id = self.edit_part
    self:CancelAmount()
    if id then self:Request("declare", id, amount) end
end

function AdvisorScreen:Submit(analysis, handbook, agent)
    local question = self.input:GetString()
    if self.closed or (self.busy and self.phase ~= "planning") or GetTime() < (self.next_submit or 0)
        or not question or not question:find("%S") then return end
    if #question > 600 then
        self:SetAnswer("问题太长了，请拆成两次问派蒙。")
        return
    end
    self.next_submit = GetTime() + 1.5
    local question_lines = Reading.Wrap("你 · " .. question, 492, function(line)
        return self:Measure(line, 18)
    end)
    if #question_lines > 3 then
        local last = Reading.Wrap(question_lines[3], 468, function(line) return self:Measure(line, 18) end)
        question_lines[3] = last[1] .. "…"
    end
    self.thread:SetString(table.concat(question_lines, "\n", 1, math.min(3, #question_lines)))
    self.input:SetString("")
    self.candidate, self.confirm_track = nil, nil
    self.offline_comparison = nil
    self.query_answer, self.query_detail, self.query_mode = nil, nil, nil
    self.query_source = nil
    self.question_seq = (self.question_seq or 0) + 1
    self.active_seq = self.question_seq
    self.busy, self.phase = true, agent and "agent" or nil
    self:SetAnswer(agent and "派蒙正在查证问题，请稍候……" or handbook and "正在查阅手册，不读取存档……"
        or analysis and "正在准备 AI 分析……" or "正在核对旅途进度……")
    self.request_expiry = GetTime() + (agent and 75 or handbook and 14 or 5)
    self:Render()
    self:Request(agent and "agent" or handbook and "handbook" or analysis and "analyze" or "ask", question, nil, self.active_seq)
end

function AdvisorScreen:Measure(line, size)
    if self.measure_size ~= size then
        self.measure:SetSize(size)
        self.measure_size = size
    end
    self.measure:SetString(line)
    local width = self.measure:GetRegionSize()
    return width
end

function AdvisorScreen:ShowReading(index)
    self.reading_page = math.max(1, math.min(index, #self.reading))
    local page = self.reading[self.reading_page]
    for line, widget in ipairs(self.answer_lines) do widget:SetString(page and page.lines[line] or "") end
    Visible(self.suggest_question, not page)
    local multiple = #self.reading > 1
    for _, widget in ipairs({self.previous_page, self.page_label, self.next_page}) do
        if multiple then widget:Show() else widget:Hide() end
    end
    if multiple then
        self.page_label:SetString(self.reading_page .. " / " .. #self.reading)
        Enable(self.previous_page, self.reading_page > 1)
        Enable(self.next_page, self.reading_page < #self.reading)
    end
    local source = page and page.source
    local confirming = self.candidate and self.confirm_track
    if confirming then
        local target = Rules.GOALS[self.candidate.goal].tab
        local active = Rules.GOALS[self.view.goal]
        self.track_note:SetString(active and self.view.goal == self.candidate.goal and ("将恢复追踪「" .. target .. "」。")
            or active and ("追踪将从「" .. active.tab .. "」切换到「" .. target .. "」。")
            or ("将开始追踪「" .. target .. "」。"))
    else
        self.track_note:SetString(source and ("手册 · " .. source) or "")
    end
    Visible(self.track_note, source or confirming)
    if page and page.source then
        self.source_button:Show()
        Enable(self.source_button, not self.busy)
    else
        self.source_button:Hide()
    end
end

function AdvisorScreen:SetReading(sections, index)
    self.reading = Reading.Paginate(sections, ANSWER_WIDTH, ANSWER_ROWS, function(line)
        return self:Measure(line, ANSWER_FONT)
    end)
    self:ShowReading(index or 1)
end

function AdvisorScreen:SetAnswer(text, source)
    self:SetReading(text and text ~= "" and {{text = text, source = source}} or {})
end

function AdvisorScreen:ShowQueryAnswer(keep_page)
    local answer = self.query_answer
    local sections = {}
    if answer.pages then
        for index, page in ipairs(answer.pages) do
            sections[index] = {
                text = page.text .. (index == 1 and answer.clarify and ("\n" .. answer.clarify) or ""),
                source = page.source, part = page.part,
            }
        end
    else
        local text = self.query_detail and answer.detail or answer.text
        if answer.clarify and not self.query_detail then text = text .. "\n" .. answer.clarify end
        sections[1] = {text = text, source = self.query_source}
    end
    self:SetReading(sections, keep_page and self.reading_page)
end

function AdvisorScreen:Receive(kind, data)
    if self.closed or (data.request_seq and data.request_seq ~= self.active_seq) then return end
    if kind == "agent_memory" then
        if self.busy or not self.view.analysis_available then return end
        self.memory_open = true
        self.memory_box:Show()
        self.memory_text:SetString(data.text)
        for id, b in pairs(self.memory_buttons) do
            Visible(b, id == "back" or (id == "confirm") == (data.confirm == true))
        end
        return
    elseif kind == "pointed" then
        local wishes = self.owner._paimon_wishes
        self:Close()
        if wishes and not wishes.closed then wishes:Close() end
        return
    elseif kind == "answer" then
        self:SetView(data.view)
        if data.answer_status == "planning" then
            self.busy, self.phase = true, "planning"
            self.request_expiry = GetTime() + Contract.lifetime + RPC_GRACE
            self:SetAnswer(data.text)
            self:Render()
            return
        end
        self.busy, self.phase, self.request_expiry, self.active_seq = false, nil, nil, nil
        self.offline_comparison = data.comparison and data.text or nil
        self.query_answer, self.query_detail = data.query_answer, nil
        self.query_mode = data.answer_status == "unavailable" and "AI 暂不可用" or "离线问答"
        self.query_source = data.source
        if self.query_answer then
            self:ShowQueryAnswer()
        else
            self:SetAnswer(data.text, data.source)
        end
    elseif kind == "view" then
        self:SetView(data)
    elseif kind == "bridge" then
        self.busy, self.phase, self.request_expiry = false, nil, nil
        if data.answer_status == "draft" then
            self.phase = "draft"
            self.request_expiry = GetTime() + Contract.answer_generation.lifetime + RPC_GRACE
        elseif not (data.preparation == "ready" and data.candidate) then
            self.active_seq = nil
        end
        self.query_source = data.source
        local candidate = data.candidate
        self.candidate = candidate and Rules.GOALS[candidate.goal] and candidate or nil
        self.confirm_track = nil
        self.candidate_expiry = self.candidate and GetTime() + (self.candidate.preparation and 60 or 30) or nil
        self.query_mode = data.agent or data.handbook or data.preparation and "织影者准备计划" or data.unavailable and "离线核实" or ANALYSIS_LABEL[data.mode]
        if data.query_answer then
            self.query_answer = data.query_answer
            if data.answer_status == "draft" then
                self.query_mode = "已核实 · 正在组织答复"
            elseif data.answer_status == "generated" then
                self.query_mode = "AI 答复 · 已核实"
            elseif data.answer_status == "fallback" then
                self.query_mode = data.answer_fallback == "facts_changed" and "状态有变 · 已重新核实"
                    or "AI 整理未完成 · 本机核实"
            end
            if not self.query_answer.detail then self.query_detail = nil end
            self:ShowQueryAnswer(data.answer_status ~= "generated")
        elseif data.ai_unavailable then
            self.query_answer, self.query_detail = nil, nil
            self.query_mode = "AI 暂不可用"
            self:SetAnswer("可重试 AI 分析，或使用离线问答。")
        elseif data.unavailable then
            self.query_answer, self.query_detail = nil, nil
            self:SetAnswer(self.offline_comparison or "本机分析或检索暂不可用，可继续查看离线步骤。")
        else
            self.query_answer, self.query_detail = nil, nil
            local lines = {}
            if data.fact and data.fact ~= "" then lines[#lines + 1] = data.fact end
            if data.source then
                lines[#lines + 1] = "手册 · " .. data.source
                if #lines == 1 and data.excerpt then lines[#lines + 1] = data.excerpt end
            end
            self:SetAnswer(table.concat(lines, "\n"), data.source)
        end
    elseif kind == "notice" then
        self.busy, self.phase, self.request_expiry, self.active_seq = false, nil, nil, nil
        self.query_answer, self.query_detail, self.query_mode = nil, nil, nil
        self:SetAnswer(data.text)
    end
    self:Render()
end

function AdvisorScreen:SetView(view)
    local before = self:MaterialRecipe()
    if self.view.id ~= view.id then
        self.supply_recipe, self.query_source, self.query_answer, self.query_detail = nil, nil, nil, nil
        for _, page in ipairs(self.reading) do page.source, page.part = nil, nil end
    end
    if self.view.id ~= view.id or self.view.goal ~= view.goal then self.candidate, self.confirm_track = nil, nil end
    self.view = view
    local after = self:MaterialRecipe()
    if self.edit_part and before.recipe ~= after.recipe then self:CancelAmount() end
end

function AdvisorScreen:Render()
    local view = self.view
    local route = view.journey
    self.goal:SetString(route and route.title or view.title)
    local facts = view.facts
    local step = route and route.text or STEPS[view.step] or "查看当前目标。"
    local boss = Rules.BOSSES[view.boss]
    if boss then
        if view.step == "challenge_boss" then
            step = string.format("暂无你的%s参战记录。查看指南，准备挑战。", boss.boss_name)
        elseif EVIDENCE_STEPS[view.step] then
            step = string.format(EVIDENCE_STEPS[view.step], facts.ingredients[1].name)
        end
    end
    local craft = view.craft
    if craft then
        if view.step == "ready" then
            step = "现在可以制作「" .. facts.name .. "」。"
        elseif view.step == "technology" and facts.station then
            step = "到" .. facts.station .. "旁制作「" .. facts.name .. "」。"
        elseif view.step == "materials" or view.step == "equipped" or view.step == "retrieve_declared" then
            for _, part in ipairs(facts.ingredients or {}) do
                if part.id == view.hint_item then
                    if view.step == "materials" then
                        step = string.format("还缺%s ×%d。%s", part.name, craft.amount, craft.source or "先确认材料来源。")
                    elseif view.step == "equipped" then
                        step = string.format("先卸下%s ×%d，放回背包。", part.name, craft.amount)
                        if craft.need and craft.need.fetch > 0 then
                            step = step .. string.format("再从营地取回 ×%d。", craft.need.fetch)
                        end
                    else
                        step = "已采用你的设定。先取回" .. part.name .. "。"
                    end
                    break
                end
            end
        end
    end
    if view.step == "check_camp" and view.camp == "none" then
        step = "可用科学机器制作旅途营地标记，查询基地的材料。"
    elseif view.step == "check_camp" and view.camp == "other_shard" then
        step = "先回基地核实证物，也可以设定已有。"
    elseif view.step == "retrieve_camp" then
        for _, part in ipairs(facts.ingredients or {}) do
            if part.id == view.hint_item and part.source then
                if craft then
                    step = string.format("从营地取回%s ×%d，先查看%s。", part.name, craft.amount, part.source)
                else
                    step = "去取" .. part.name .. "，位置：" .. part.source .. "。"
                end
                break
            end
        end
    end
    self.step:SetString(step)
    local material_recipe, recipe_index = self:MaterialRecipe()
    self:RenderMaterials(material_recipe)
    if route then
        local progress = string.format("月亮 · %s　暗影 · %s",
            ROUTE_STATUS[route.statuses[1]] or "", ROUTE_STATUS[route.statuses[2]] or "")
        local previous = route.previous
        if previous then
            local title = previous.title or ROUTE_STATUS[previous.status] or "待核实"
            progress = progress .. "\n第" .. previous.day .. "天记录 · " .. title
        elseif route.source and SOURCE[route.source] then
            progress = progress .. "\n依据 · " .. SOURCE[route.source]
        end
        self.progress:SetString(progress)
    elseif boss then
        self.progress:SetString(string.format("首领击败 %s　个人参战 %s　手册收录 %s",
            view.defeated and "有记录" or "暂无记录", view.participated and "已确认" or "待确认",
            view.recorded and "完成" or "待完成"))
    elseif craft then
        local route = {}
        for _, parent in ipairs(craft.parents or {}) do route[#route + 1] = parent.name end
        route[#route + 1] = facts.name
        self.progress:SetString(table.concat(route, " → "))
    else self.progress:SetString("") end
    local track = "可选择一个目标"
    if view.goal then
        local goal_status = (view.goal == view.id and view.recorded) and "已完成"
            or (view.paused and "已暂停" or "追踪中")
        track = goal_status .. " · " .. Rules.GOALS[view.goal].title
    end
    self.status:SetString(view.recorded and view.goal ~= view.id and ("本目标已完成　·　" .. track) or track)
    self.status:SetColour(unpack(view.goal == view.id and view.recorded and Book.green or Book.ink))
    self.camp:SetString(CAMP[view.camp] or "")
    self.pause:SetText(view.paused and "恢复目标" or "暂停目标")
    self.guide:SetText(view.guide_goal and "查看准备" or "查看指南")
    for id, button in pairs(self.tabs) do
        if id == view.id then button:Select() else button:Unselect() end
        Enable(button, not self.busy)
    end
    Enable(self.track, not (self.busy or view.goal == view.id or view.recorded))
    Enable(self.pause, not self.busy and view.goal ~= nil)
    Enable(self.point, not self.busy and view.point)
    Enable(self.guide, not self.busy and (view.guide or view.guide_goal))
    for _, button in ipairs({self.track, self.pause, self.guide, self.point}) do
        Visible(button, not self.edit_part)
    end
    Visible(self.quiet, route and not self.edit_part)
    if route then
        self.quiet:SetText(route.quiet and "开启建议" or "静音建议")
        Enable(self.quiet, not self.busy)
    end
    local suggestion = route and route.opportunity
    Visible(self.suggestion, suggestion ~= nil and not self.edit_part)
    Visible(self.suggestion_open, suggestion ~= nil and not self.edit_part)
    Visible(self.suggestion_skip, suggestion ~= nil and not self.edit_part)
    if suggestion then
        self.suggestion:SetString(suggestion.text)
        Enable(self.suggestion_open, not self.busy)
        Enable(self.suggestion_skip, not self.busy)
    end
    Visible(self.recipe_button, craft and craft.parents and #craft.parents > 0)
    if craft and craft.parents and #craft.parents > 0 then
        self.recipe_button:SetText(recipe_index == 1 and "当前步骤" or "上一级配方")
        Enable(self.recipe_button, not self.busy)
    end
    Visible(self.amount_box, self.edit_part ~= nil)

    local analysis = view.analysis_available == true
    self.mode_label:SetString(self.phase == "planning" and "AI 分析中" or self.busy and "正在核实"
        or self.query_mode or (analysis and "可选 AI 已开启" or "本机离线"))
    self.send:SetPosition(analysis and 271 or 454, -313)
    self.send:SetText(analysis and "离线问答" or "问派蒙")
    self.send:SetImageNormalColour(analysis and {.53, .40, .26, .12} or WARM)
    self.send:SetImageFocusColour(analysis and {.56, .39, .22, .23} or {.91, .73, .47, 1})
    Visible(self.analyze, analysis)
    Visible(self.handbook, analysis)
    Visible(self.agent, analysis)
    Visible(self.memory, analysis and self.candidate == nil)
    Enable(self.memory, not self.busy)
    if not analysis or self.busy or self.candidate then
        self.memory_open = nil
        self.memory_box:Hide()
    end
    Visible(self.prepare, analysis and view.id == "journey_shadow")
    Enable(self.prepare, not self.busy)
    local can_submit = not self.busy or self.phase == "planning"
    Enable(self.send, can_submit)
    Enable(self.analyze, can_submit)
    Enable(self.handbook, can_submit)
    Enable(self.agent, can_submit)
    Visible(self.query_more, self.query_answer and self.query_answer.detail and not self.query_answer.pages)
    if self.query_answer then
        self.query_more:SetText(self.query_detail and "返回答复" or self.query_answer.guide and "查看攻略" or "查看详情")
    end
    self:ShowReading(self.reading_page or 1)
    Visible(self.analysis_track, self.candidate ~= nil)
    if self.candidate then
        self.analysis_track:SetText(self.confirm_track and "确认追踪" or self.candidate.preparation and "追踪暗影主线" or "查看追踪建议")
        Enable(self.analysis_track, not self.busy)
    end
end

function AdvisorScreen:RenderMaterials(recipe)
    local parts = recipe.ingredients or {}
    local is_recipe = recipe.recipe ~= nil
    self.material_title:SetString(is_recipe and ("材料 · " .. recipe.name) or "材料")
    self.material_header:SetString(is_recipe and "可用 / 所需" or "随身 / 所需")
    for _, widget in ipairs({self.item_header, self.material_header, self.equipped_header, self.table_rule}) do
        Visible(widget, #parts > 0)
    end
    Visible(self.no_ingredients, #parts == 0)
    for index, row in ipairs(self.ingredients) do
        local part = parts[index]
        row.part = part
        local stock = {}
        if part then
            local available = (is_recipe and part.usable or part.carried) or 0
            row.label:SetString(part.name)
            row.count:SetString(available .. " / " .. (part.required or "—"))
            row.count:SetColour(unpack(part.required and available >= part.required and Book.green or Book.ink))
            row.equipped:SetString(tostring(part.held or "—"))
            if is_recipe then stock[#stock + 1] = "随身 " .. (part.carried or 0) end
            if part.camp ~= nil then stock[#stock + 1] = "营地 " .. part.camp end
            if part.declared then stock[#stock + 1] = "自报 " .. part.declared end
            if part.last_day and part.last_seen ~= nil then
                stock[#stock + 1] = "第" .. part.last_day .. "天营地 " .. part.last_seen
            end
            row.stock:SetString(table.concat(stock, " · "))
        end
        for _, widget in ipairs({row.label, row.count, row.equipped, row.rule}) do
            Visible(widget, part ~= nil)
        end
        Visible(row.stock, #stock > 0)
        Visible(row.button, part and (part.can_declare or part.declared))
        if part then
            row.button:SetText(part.declared and "撤销设定" or "设定已有")
            Enable(row.button, not self.busy)
        end
    end
end

function AdvisorScreen:OnUpdate()
    if not self.owner:IsValid() or self.owner:HasTag("playerghost") then self:Close(); return end
    if self.request_expiry and GetTime() > self.request_expiry then
        if self.phase == "draft" then
            self.phase, self.request_expiry, self.active_seq = nil, nil, nil
            self.query_mode = "AI 整理未完成 · 本机核实"
            self:Render()
        elseif self.phase == "planning" then
            self:Receive("bridge", {ai_unavailable = true})
        else
            self:Receive("notice", {text = "这次没有收到回复。你仍可查看实时目标。"})
        end
    end
    if self.candidate_expiry and GetTime() >= self.candidate_expiry then
        self.candidate, self.confirm_track, self.candidate_expiry = nil, nil, nil
        self:Render()
    end
end

function AdvisorScreen:Close()
    if self.closed then return end
    self.closed = true
    TheFrontEnd:PopScreen(self)
end

function AdvisorScreen:OnDestroy()
    if self.owner._lumine_advisor_screen == self then self.owner._lumine_advisor_screen = nil end
    if self.owner:IsValid() then self:Request("close") end
    AdvisorScreen._base.OnDestroy(self)
end

function AdvisorScreen:OnControl(control, down)
    if AdvisorScreen._base.OnControl(self, control, down) then return true end
    if not down and (control == CONTROL_CANCEL or control == CONTROL_MENU_BACK or control == CONTROL_PAUSE) then
        self:Close()
    end
    return true
end

return AdvisorScreen
