local Query = require("paimon/advisor_query")

local M = {
    version = 2,
    lifetime = 8,
    max_card_bytes = 540,
    max_page_bytes = 540,
    max_cards = 36,
    max_pages = 9,
    kinds = {"live", "history", "reported", "unknown", "handbook", "action", "progress", "blocker"},
    links = {"先看眼下。", "目前核实到的是：", "这趟先这样安排。",
        "出发前，", "接下来，", "准备时，", "下一步：", "优先考虑：", "再看准备。", "还有一项要确认。",
        "还有这点要留意。", "至于过去的记录，", "作为参考，", "你登记的是：", "按手册，",
        "说到常见位置，", "再补一条手册信息。", "另外，", "相关条件是：", "分开看会更清楚。",
        "先处理这项。", "另一项是：", "如果你打算继续，"},
    link_kinds = {["先看眼下。"] = "live", ["目前核实到的是："] = "live",
        ["至于过去的记录，"] = "history", ["你登记的是："] = "reported",
        ["按手册，"] = "handbook", ["说到常见位置，"] = "handbook",
        ["再补一条手册信息。"] = "handbook",
        ["这趟先这样安排。"] = "action", ["下一步："] = "action", ["优先考虑："] = "action"},
}

function M.Build(query, evidence)
    local cards = Query.AnswerCards(query, evidence)
    if #cards < 1 or #cards > M.max_cards then return end
    for _, card in ipairs(cards) do
        if #card.text > M.max_card_bytes then return end
    end
    return cards
end

local function LinkText(text, kind)
    if text == "" then return true end
    for _, link in ipairs(M.links) do
        if text:sub(1, #link) == link then
            return (not M.link_kinds[link] or M.link_kinds[link] == kind) and LinkText(text:sub(#link + 1), kind)
        end
    end
    local punctuation = text:sub(1, 1) == " " and " " or text:sub(1, 3)
    return (punctuation == " " or punctuation == "。" or punctuation == "，" or punctuation == "；"
        or punctuation == "：" or punctuation == "、") and LinkText(text:sub(#punctuation + 1), kind)
end

function M.Render(paragraphs, cards, references, resolve)
    if type(paragraphs) ~= "table" or #paragraphs < 1 or #paragraphs > M.max_pages then return end
    local pages, used = {}, {}
    for key in pairs(paragraphs) do
        if type(key) ~= "number" or key % 1 ~= 0 or key < 1 or key > #paragraphs then return end
    end
    for index = 1, #paragraphs do
        local draft = paragraphs[index]
        if type(draft) ~= "string" or #draft > 480 then return end
        local part, valid, cited = nil, true, false
        local cursor = 1
        for from, id, to in draft:gmatch("()%{(%d+)%}()") do
            local card = cards[tonumber(id)]
            if not card or not LinkText(draft:sub(cursor, from - 1), card.kind) then return end
            cursor = to
        end
        if not LinkText(draft:sub(cursor)) then return end
        local text = draft:gsub("%{(%d+)%}", function(id)
            local number = tonumber(id)
            local card = cards[number]
            if not card or tostring(number) ~= id or used[number] or part and part ~= card.part then
                valid = false
                return ""
            end
            part, used[number] = card.part, true
            cited = cited or card.kind == "handbook"
            return card.text
        end)
        if not valid or not part or #text > M.max_page_bytes then return end
        local entry = cited and references[part] and resolve(references[part])
        if cited and not entry then return end
        pages[index] = {text = text, part = part ~= 0 and part or nil, source = entry and entry.title or nil}
    end
    for id, card in ipairs(cards) do
        if card.required and not used[id] then return end
    end
    return pages
end

return M
