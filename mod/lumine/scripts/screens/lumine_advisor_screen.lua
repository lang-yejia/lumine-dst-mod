local Screen = require("widgets/screen")
local Widget = require("widgets/widget")
local Image = require("widgets/image")
local ImageButton = require("widgets/imagebutton")
local Text = require("widgets/text")
local TextEdit = require("widgets/textedit")
local Advisor = require("paimon/advisor")
local Rules = require("paimon/advisor_rules")
local Journey = require("paimon/advisor_journey")

local FONT = NEWFONT or UIFONT
local INK = {.20, .13, .09, 1}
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

local function Label(root, label, size, x, y, width, height)
    local text = root:AddChild(Text(FONT, size, label, INK))
    text:SetPosition(x, y)
    text:SetRegionSize(width, height)
    text:SetHAlign(ANCHOR_LEFT)
    text:EnableWordWrap(true)
    text:SetClickable(false)
    return text
end

local function Button(root, label, x, y, width, fn, height)
    local button = root:AddChild(ImageButton("images/frontend.xml", "button_long.tex",
        "button_long_highlight.tex", "button_long_disabled.tex", "button_long_down.tex", nil, {1, 1}, {0, 0}))
    button.scale_on_focus = false
    button:ForceImageSize(width, height or 39)
    button:SetPosition(x, y)
    button:SetFont(FONT)
    button:SetDisabledFont(FONT)
    button:SetTextSize(19)
    button:SetTextColour(unpack(INK))
    button:SetTextFocusColour(.17, .09, .04, 1)
    button:SetTextDisabledColour(.42, .33, .26, 1)
    button:SetText(label)
    button:SetOnClick(fn)
    return button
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
    local paper = root:AddChild(Image("images/quagmire_recipebook.xml", "quagmire_recipe_menu_bg.tex"))
    paper:SetSize(910, 600)
    paper:SetClickable(false)
    Label(root, "派蒙旅途向导", 32, 0, 254, 790, 41)
    self.tabs = {}
    self.quiet = Button(root, "静音建议", 66, 254, 108, function()
        self:Request("quiet", self.view.journey.quiet and "off" or "on")
    end, 33)
    for index, id in ipairs(Journey.ORDER) do
        self.tabs[id] = Button(root, Rules.GOALS[id].tab, 81 + index * 121, 254, 112, function()
            self:Request("preview", id)
        end, 34)
    end
    local tab_spacing = math.min(130, 650 / #Rules.ORDER)
    for index, id in ipairs(Rules.ORDER) do
        local x = -391 + (index - .5) * tab_spacing
        self.tabs[id] = Button(root, Rules.GOALS[id].tab, x, 203, tab_spacing - 7, function()
            self:Request("preview", id)
        end)
    end
    self.close = Button(root, "关闭", 323, 203, 118, function() self:Close() end)

    self.goal = Label(root, "", 25, -189, 145, 410, 36)
    self.step = Label(root, "", 19, -190, 97, 410, 65)
    self.ingredients = {}
    for index = 1, 5 do
        local y = 48 - (index - 1) * 29
        local row = {label = Label(root, "", 16, -251, y + 7, 285, 17),
            stock = Label(root, "", 13, -251, y - 8, 285, 14)}
        row.button = Button(root, "设定已有", -50, y, 107, function()
            self:Declare(row.part)
        end, 27)
        row.button:SetTextSize(17)
        self.ingredients[index] = row
    end
    self.progress = Label(root, "", 17, 207, 145, 360, 47)
    self.thread = Label(root, "", 19, 207, 87, 360, 65)
    self.answer = Label(root, "", 20, 207, 3, 360, 95)
    self.suggestion = Label(root, "", 15, 126, -71, 195, 42)
    self.suggestion_open = Button(root, "查看", 262, -71, 69, function()
        self:Request("opportunity", self.view.journey.opportunity.id)
    end, 30)
    self.suggestion_skip = Button(root, "不再提示", 342, -71, 82, function()
        self:Request("dismiss", self.view.journey.opportunity.id)
    end, 30)
    self.query_more = Button(root, "查看详情", 323, -71, 125, function()
        if self.query_answer.pages then
            self.query_page = self.query_page % #self.query_answer.pages + 1
        else
            self.query_detail = not self.query_detail
        end
        self:ShowQueryAnswer()
        self:Render()
    end, 30)
    self.status = Label(root, "", 18, 0, -161, 790, 34)

    self.track = Button(root, "设为目标", -323, -116, 128, function() self:Request("track", self.view.id) end)
    self.pause = Button(root, "暂停目标", -184, -116, 128, function()
        self:Request("pause", self.view.paused and "off" or "on")
    end)
    self.guide = Button(root, "查看指南", -45, -116, 128, function() self:Request("guide") end)
    self.point = Button(root, "标记位置", 94, -116, 128, function() self:Request("point") end)
    self.recipe_button = Button(root, "上一级配方", 230, -116, 126, function() self:CycleRecipe() end)
    self.source_button = Button(root, "打开出处", 343, -116, 94, function()
        local pages = self.query_answer and self.query_answer.pages
        local part = pages and pages[self.query_page].part
        self:Request("bridge_source", part and tostring(part) or nil)
    end)
    self.analysis_track = Button(root, "查看追踪建议", 230, -116, 126, function()
        if not self.candidate then return end
        if self.confirm_track then
            self:Request("analysis_track", self.candidate.id)
            self.candidate, self.confirm_track = nil, nil
        else
            self.confirm_track = true
            local target = Rules.GOALS[self.candidate.goal].tab
            local active = Rules.GOALS[self.view.goal]
            self.answer:SetString(active and ("追踪将从「" .. active.tab .. "」切换到「" .. target .. "」。")
                or ("将开始追踪「" .. target .. "」。"))
        end
        self:Render()
    end)

    local field = root:AddChild(Image("images/global.xml", "square.tex"))
    self.input_field = field
    field:SetSize(625, 43)
    field:SetTint(.91, .85, .69, .94)
    field:SetPosition(-83, -212)
    field:SetClickable(false)
    self.input = root:AddChild(TextEdit(FONT, 21, "", INK))
    self.input:SetPosition(-84, -212)
    self.input:SetRegionSize(608, 39)
    self.input:SetHAlign(ANCHOR_LEFT)
    self.input:SetTextLengthLimit(180)
    self.input.OnTextEntered = function() self:Submit(self.view and self.view.analysis_available == true) end
    self.send = Button(root, "问派蒙", 323, -212, 127, function() self:Submit() end)
    self.analyze = Button(root, "AI 分析", 323, -212, 119, function() self:Submit(true) end)
    Label(root, "试试问「月亮主线下一步」或「精制折叠工具还缺什么」。", 16, 0, -253, 790, 25)
    self.amount = root:AddChild(TextEdit(FONT, 21, "", INK))
    self.amount:SetRegionSize(96, 36)
    self.amount:SetPosition(108, -78)
    self.amount:SetTextLengthLimit(3)
    self.amount.OnTextEntered = function() self:ConfirmAmount() end
    self.confirm_amount = Button(root, "确认数量", 228, -78, 109, function() self:ConfirmAmount() end)
    self.cancel_amount = Button(root, "取消", 338, -78, 85, function() self:CancelAmount() end)
    self.default_focus = self.input
    owner._lumine_advisor_screen = self
    self:StartUpdating()
    self:Render()
end)

function AdvisorScreen:Request(action, argument, amount)
    Advisor.Request(action, self.session, argument, amount, self.view.revision)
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
        self.answer:SetString("输入你确认能取得的材料总量。")
        self:Render()
        self.amount:SetEditing(true)
    end
end

function AdvisorScreen:CancelAmount()
    self.edit_part = nil
    self.amount:SetEditing(false)
    self.answer:SetString("")
    self:Render()
end

function AdvisorScreen:ConfirmAmount()
    local text = self.amount:GetString()
    local amount = text and text:match("^%d+$") and tonumber(text)
    if not amount or amount < 1 or amount > Rules.MAX_DECLARATION then
        self.answer:SetString("请输入 1 到 " .. Rules.MAX_DECLARATION .. " 的整数。")
        return
    end
    local id = self.edit_part
    self:CancelAmount()
    if id then self:Request("declare", id, amount) end
end

function AdvisorScreen:Submit(analysis)
    local question = self.input:GetString()
    if self.busy or GetTime() < (self.next_submit or 0) or not question or not question:find("%S") then return end
    if #question > 600 then self.answer:SetString("问题太长了，请拆成两次问派蒙。"); return end
    self.next_submit = GetTime() + 1.5
    self.thread:SetMultilineTruncatedString("你 · " .. question, 3, 360, nil, "…")
    self.input:SetString("")
    self.citation, self.candidate, self.confirm_track = nil, nil, nil
    self.offline_comparison = nil
    self.query_answer, self.query_detail, self.query_mode, self.query_page = nil, nil, nil, nil
    self.answer:SetString("正在核对旅途进度……")
    self.busy = true
    self.request_expiry = GetTime() + 5
    self:Render()
    self:Request(analysis and "analyze" or "ask", question)
end

function AdvisorScreen:ShowQueryAnswer()
    local answer = self.query_answer
    local page = answer.pages and answer.pages[self.query_page or 1]
    local text = page and page.text or self.query_detail and answer.detail or answer.text
    if page then self.citation = page.source end
    if answer.clarify and (self.query_page or 1) == 1 then text = text .. "\n" .. answer.clarify end
    if self.query_mode then text = self.query_mode .. "\n" .. text end
    self.answer:SetSize(answer.guide and 16 or 20)
    self.answer:SetMultilineTruncatedString(text, answer.guide and 5 or 4, 360, nil, "…", true, 16)
end

function AdvisorScreen:Receive(kind, data)
    if kind == "pointed" then
        local wishes = self.owner._paimon_wishes
        self:Close()
        if wishes and not wishes.closed then wishes:Close() end
        return
    elseif kind == "answer" then
        self.busy, self.request_expiry = false, nil
        self:SetView(data.view)
        self.offline_comparison = data.comparison and data.text or nil
        self.query_answer, self.query_detail, self.query_mode, self.query_page = data.query_answer, nil, nil, 1
        self.citation = data.source
        if self.query_answer then
            self:ShowQueryAnswer()
        else
            self.answer:SetSize(20)
            self.answer:SetMultilineTruncatedString(data.text, 4, 360, nil, "…", data.comparison, 16)
        end
    elseif kind == "view" then
        self:SetView(data)
    elseif kind == "bridge" then
        self.busy, self.request_expiry = false, nil
        self.citation = data.source
        local candidate = data.candidate
        self.candidate = candidate and Rules.GOALS[candidate.goal] and candidate or nil
        self.confirm_track = nil
        self.candidate_expiry = self.candidate and GetTime() + 30 or nil
        if data.query_answer then
            self.query_answer = data.query_answer
            if data.answer_status == "generated" or not self.query_page
                or data.query_answer.pages and self.query_page > #data.query_answer.pages then
                self.query_page = 1
            end
            self.query_mode = data.unavailable and "离线核实" or ANALYSIS_LABEL[data.mode]
            if data.answer_status == "draft" then
                self.query_mode = "已核实 · 正在组织答复"
            elseif data.answer_status == "generated" then
                self.query_mode = "AI 答复 · 已核实"
            elseif data.answer_status == "fallback" then
                self.query_mode = data.answer_fallback == "facts_changed" and "状态有变 · 已重新核实"
                    or "AI 整理未完成 · 本机核实"
            end
            if not self.query_answer.detail then self.query_detail = nil end
            self:ShowQueryAnswer()
        elseif data.ai_unavailable then
            self.answer:SetString("AI 分析暂不可用，可重试或使用离线问答。")
        elseif data.unavailable then
            if self.offline_comparison then
                self.answer:SetMultilineTruncatedString("离线规则\n" .. self.offline_comparison, 4, 360, nil, "…", true, 16)
            else
                self.answer:SetString("本机分析或检索暂不可用，可继续查看离线步骤。")
            end
        else
            local lines = {}
            local label = ANALYSIS_LABEL[data.mode]
            if label then lines[#lines + 1] = label end
            if data.fact and data.fact ~= "" then lines[#lines + 1] = data.fact end
            if data.source then
                lines[#lines + 1] = "手册 · " .. data.source
                if #lines == 1 and data.excerpt then lines[#lines + 1] = data.excerpt end
            end
            self.answer:SetSize(20)
            self.answer:SetMultilineTruncatedString(table.concat(lines, "\n"), 4, 360, nil, "…", data.comparison, 16)
        end
    elseif kind == "notice" then
        self.busy, self.request_expiry = false, nil
        self.answer:SetString(data.text or "")
    end
    self:Render()
end

function AdvisorScreen:SetView(view)
    local before = self:MaterialRecipe()
    if self.view.id ~= view.id then
        self.supply_recipe, self.citation, self.query_answer, self.query_detail, self.query_mode, self.query_page =
            nil, nil, nil, nil, nil, nil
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
    for index, row in ipairs(self.ingredients) do
        local part = material_recipe.ingredients and material_recipe.ingredients[index]
        row.part = part
        if part then
            local stock = string.format("身上 %d/%d", (part.carried or 0) + part.held, part.required)
            if part.camp ~= nil then stock = stock .. " · 基地 " .. part.camp end
            if part.declared then stock = stock .. " · 自报 " .. part.declared end
            if part.last_day then stock = stock .. " · 第" .. part.last_day .. "天基地 " .. part.last_seen end
            if part.held > 0 then stock = stock .. " · 装备中" end
            row.label:SetString(part.name)
            row.stock:SetString(stock)
            row.label:Show()
            row.stock:Show()
            if part.can_declare or part.declared then
                row.button:SetText(part.declared and "撤销设定" or "设定已有")
                row.button:Show()
                if self.busy then row.button:Disable() else row.button:Enable() end
            else row.button:Hide() end
        else
            row.label:Hide()
            row.stock:Hide()
            row.button:Hide()
        end
    end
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
    local material_title = craft and ("　　材料 · " .. material_recipe.name) or ""
    self.status:SetString(track .. "　　" .. (CAMP[view.camp] or "") .. material_title)
    self.pause:SetText(view.paused and "恢复目标" or "暂停目标")
    self.guide:SetText(view.guide_goal and "查看准备" or "查看指南")
    for id, button in pairs(self.tabs) do
        if self.busy or id == view.id then button:Disable() else button:Enable() end
    end
    if self.busy or view.goal == view.id or view.recorded then self.track:Disable() else self.track:Enable() end
    if self.busy or not view.goal then self.pause:Disable() else self.pause:Enable() end
    if self.busy or not view.point then self.point:Disable() else self.point:Enable() end
    if self.busy then self.send:Disable() else self.send:Enable() end
    local analysis_available = view.analysis_available == true
    if self.layout_analysis ~= analysis_available then
        self.layout_analysis = analysis_available
        self.input_field:SetSize(analysis_available and 500 or 625, 43)
        self.input_field:SetPosition(analysis_available and -145 or -83, -212)
        self.input:SetRegionSize(analysis_available and 483 or 608, 39)
        self.input:SetPosition(analysis_available and -146 or -84, -212)
        self.send:SetPosition(analysis_available and 195 or 323, -212)
        self.send:SetText(analysis_available and "离线问答" or "问派蒙")
    end
    if analysis_available then
        self.analyze:Show()
        if self.busy then self.analyze:Disable() else self.analyze:Enable() end
    else
        self.analyze:Hide()
    end
    if self.busy or not (view.guide or view.guide_goal) then self.guide:Disable() else self.guide:Enable() end
    if route then
        self.quiet:SetText(route.quiet and "开启建议" or "静音建议")
        self.quiet:Show()
        if self.busy then self.quiet:Disable() else self.quiet:Enable() end
    else
        self.quiet:Hide()
    end
    local suggestion = route and route.opportunity
    local pages = self.query_answer and self.query_answer.pages
    local query_details = self.query_answer and (self.query_answer.detail or pages and #pages > 1) and not self.edit_part
    if query_details then
        local label = pages and ("下一页 " .. self.query_page .. "/" .. #pages)
            or self.query_detail and "返回答复" or self.query_answer.guide and "查看攻略" or "查看详情"
        self.query_more:SetText(label)
        self.query_more:Show()
    else
        self.query_more:Hide()
    end
    if suggestion and not self.edit_part and not query_details then
        self.suggestion:SetString(suggestion.text)
        self.suggestion:Show()
        for _, button in ipairs({self.suggestion_open, self.suggestion_skip}) do
            button:Show()
            if self.busy then button:Disable() else button:Enable() end
        end
    else
        self.suggestion:Hide()
        self.suggestion_open:Hide()
        self.suggestion_skip:Hide()
    end
    if craft and craft.parents and #craft.parents > 0 then
        self.recipe_button:SetText(recipe_index == 1 and "当前步骤" or "上一级配方")
        self.recipe_button:Show()
        if self.busy then self.recipe_button:Disable() else self.recipe_button:Enable() end
    else
        self.recipe_button:Hide()
    end
    if self.citation then
        self.source_button:Show()
        if self.busy then self.source_button:Disable() else self.source_button:Enable() end
    else
        self.source_button:Hide()
    end
    if self.candidate then
        self.analysis_track:SetText(self.confirm_track and "确认追踪" or "查看追踪建议")
        self.analysis_track:Show()
        if self.busy then self.analysis_track:Disable() else self.analysis_track:Enable() end
    else
        self.analysis_track:Hide()
    end
    for _, widget in ipairs({self.amount, self.confirm_amount, self.cancel_amount}) do
        if self.edit_part then widget:Show() else widget:Hide() end
    end
end

function AdvisorScreen:OnUpdate()
    if not self.owner:IsValid() or self.owner:HasTag("playerghost") then self:Close(); return end
    if self.request_expiry and GetTime() > self.request_expiry then
        self:Receive("notice", {text = "这次没有收到回复。你仍可查看实时目标。"})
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
