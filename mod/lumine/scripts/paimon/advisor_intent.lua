local M = {}

local function Position(question, terms)
    local first
    for _, term in ipairs(terms) do
        local at = question:find(term, 1, true)
        if at and (not first or at < first) then first = at end
    end
    return first
end

local function Has(question, terms)
    return Position(question, terms) ~= nil
end

local SAVE = {"这世界", "这个世界", "我的世界", "我这世界", "这档", "这个档", "我的档", "存档",
    "结合进度", "my world", "my save", "this save"}
local TIME = {"现在", "目前", "当前", "现阶段", "今天", "今晚", "明天", "这会", "此刻", "眼下", "当下", "刚才", "刚刚",
    "right now", "today", "tonight"}
local PLAN = {"我打算", "我准备", "我想", "我还在", "我在", "准备去", "要不要去", "这趟", "这一趟", "跑一趟", "出发",
    "上去", "下去", "回地表", "回地面", "赶过去", "跑去", "过去等", "出门", "赶去", "要去", "去地表", "should i"}
local VERIFY = {"帮我核实", "查一下我", "实际进度", "按我这个档", "结合我", "请查我的",
    "看我这", "查我这", "看看我", "看一下我", "核对我", "核实一下", "核实下", "确认一下", "对照我", "查查我",
    "查裂隙", "查一下裂隙", "核实裂隙", "确认裂隙", "看看裂隙", "check my"}
local ENCOUNTER = {"出现", "生成", "遇到", "遇见", "遇上", "碰到", "碰见", "碰上", "撞见", "撞上", "见到",
    "刷出", "刷到", "蹲到", "蹲它", "找到", "去找", "找得到", "出没", "召唤", "触发", "spawn", "summon", "encounter", "find"}
local READY = {"有戏", "有希望", "有机会", "值得去", "值得跑", "白跑", "白走", "扑空", "白去", "能不能", "合适", "适合",
    "可以", "行不行", "来得及", "够不够", "条件齐", "条件够", "就绪", "准备好", "能碰", "能遇", "能撞",
    "能见", "能出", "能打", "能刷", "能召", "能叫", "能找", "能看见", "能看到", "碰得到", "蹲得到",
    "可不可以", "能直接", "有没有", "有吗", "出了没", "出了吗", "刷了吗", "在不在", "还在吗", "can i"}
local ADVANCE = {"推进", "接着做", "接着推", "继续推", "继续做", "进度", "下一步", "哪一步", "先做什么",
    "先做啥", "先做哪", "先干什么", "先干啥", "先干哪", "先从哪", "从哪开始", "从哪儿开始", "还要走哪些", "还没做完",
    "先办哪", "还得过哪些", "还卡在哪", "做到哪", "开始推", "先完成", "走到哪一步", "怎么推进", "what next"}
local CONDITIONAL = {"假如", "假设", "假定", "假若", "要是", "如果", "suppose", "what if", "if "}
local NEGATIVE_REQUEST = {"不想看", "不想听", "不问", "不查", "不看", "不是问", "不是要查", "别查", "别看", "别读",
    "别用", "别管", "别核实", "跳过", "忽略", "不要查", "不要看", "不要讲", "不要核实", "不要用", "不要算", "不参考",
    "not asking", "don't check", "skip", "ignore"}
for _, qualifier in ipairs({"不用", "不必", "无须", "无需", "不需要"}) do
    for _, verb in ipairs({"看", "查", "核实", "确认", "讲", "介绍", "说", "问", "比较", "对比", "用", "参考", "读", "算"}) do
        NEGATIVE_REQUEST[#NEGATIVE_REQUEST + 1] = qualifier .. verb
    end
end

function M.Read(question, travel)
    local where = Has(question, {"在哪", "哪里", "哪儿", "何处", "到哪", "去哪", "where"})
    local fight = Has(question, {"怎么打", "怎样打", "打法", "如何打", "怎么躲", "how to fight"})
    local prep = Has(question, {"带什么", "最好带", "带点什么", "备什么", "什么装备", "用什么武器"})
        or Has(question, {"武器", "装备", "护甲", "防具", "补血", "治疗"}) and Has(question, {"要用", "还缺", "够不够"})
    local encounter = Has(question, ENCOUNTER)
    local conditions = Has(question, {"前置", "条件", "机制", "触发"})
    local navigation = Has(question, {"哪条路", "which route"})
    local guide = where or fight or encounter or conditions
    local verify, save, time, plan = Has(question, VERIFY), Has(question, SAVE), Has(question, TIME), Has(question, PLAN)
    local ready = Has(question, READY)
    local hypothetical_at = Position(question, CONDITIONAL)
    local preamble = hypothetical_at and question:sub(1, hypothetical_at - 1) or ""
    local hypothetical = hypothetical_at ~= nil and not (Has(preamble, SAVE) or Has(preamble, PLAN)
        or Has(preamble, {"我现在", "我目前", "我正", "我眼下"}))
    local generic = Has(question, {"一般", "通常", "平时", "通用", "只问攻略", "只想知道原理", "只想知道机制",
        "理论上", "标准打法", "固定条件", "原版机制", "in general"})
    local stock = Has(question, {"还缺", "还差", "还短", "缺哪些", "缺几", "差几个", "缺什么", "背包", "包里",
        "身上", "随身", "手里", "手上", "手头有", "库存", "营地", "箱里", "还得带", "还要带", "还得补", "还要补"})
    local generic_inventory = Has(question, {"材料", "物资", "补给", "清单", "缺什么", "缺点什么", "短哪些", "有什么",
        "取什么", "取点什么", "取哪些",
        "拿点什么", "要带些", "盘一下", "盘点", "清点", "备些什么"})
    local materials = stock or Has(question, {"够不够", "数量", "有几", "多少", "几个", "几块", "几把",
        "得带几", "how many", "inventory"}) or generic_inventory and Has(question, {"缺", "取", "拿", "备", "带", "盘", "点"})
    local check_world = verify and (save or Has(question, {"裂隙", "现场", "世界", "大门", "状态", "活跃", "现在", "目前"}))
    local world = check_world and not hypothetical or not hypothetical and not generic and (verify or (not fight and (save
        or time and (ready or encounter)
        or (plan or travel) and ready or ready and encounter and Has(question, {"我", "这趟", "去", "can i"}))))
    local progress = not hypothetical and not generic and not navigation and Has(question, ADVANCE)
    local camp = Has(question, {"营地", "基地", "箱里", "camp"})
    local deliver = Has(question, {"交给", "交哪", "给谁", "提交", "交钥石", "交付对象", "hand in", "give"})
    local follow = Has(question, {"这个首领", "刚才那个", "上一个", "然后呢"})
        or question:find("^那") or question:find("^它") or question:find("^牠") or question:find("^接下来")
        or question:find("^还差") or question:find("^还缺") or question:find("^还要") or question:find("^现在够")
        or question:find("^还有戏") or question:find("^又得")
    local stock_follow = Has(question, {"那它", "那个", "这些", "这件", "还差", "还缺", "还要带", "还要补", "还得补",
        "还剩", "还有几", "够不够", "够用", "现在够", "营地呢", "包里呢"})
    return {where = where, fight = fight, prep = prep, guide = guide, navigation = navigation, world = world, ready = ready,
        progress = progress, materials = materials and not hypothetical and not generic,
        stock = stock, stock_context = stock or time or plan, generic_inventory = generic_inventory,
        camp = camp, deliver = deliver, follow = follow, stock_follow = stock_follow,
        hypothetical = hypothetical or generic, verify = verify, travel = plan and not hypothetical and not generic,
        preamble = save and not (verify or guide or progress or ready or materials or Has(question, {"裂隙", "看看", "查查"})),
        forecast = Has(question, {"今晚", "明天", "后天", "下次", "过几天", "tonight", "tomorrow"}),
        asks = guide or prep or ready or materials or deliver or progress or world or follow
            or Has(question, {"做法", "怎么办", "怎么弄", "怎么做", "怎么获得"})}
end

function M.Excludes(text)
    -- The last character of these adverbs is shared with the negative imperative.
    local operators = text:gsub("分别", "分开"):gsub("特别", "特意"):gsub("个别", "少数")
    local at = Position(operators, NEGATIVE_REQUEST)
    if not at then return end
    local scope = text:sub(at)
    local exclude = {
        save = Has(scope, SAVE) or Has(scope, {"本档", "世界状态", "实况", "一切现场"}),
        world = Has(scope, {"裂隙", "现场", "现在", "大门状态", "出现状态", "实时"}),
        materials = Has(scope, {"库存", "材料", "物资", "清单", "缺多少"}),
        camp = Has(scope, {"营地", "箱子", "箱里", "基地", "camp"}),
        carried = Has(scope, {"背包", "包里", "随身", "身上"}),
        progress = Has(scope, {"进度", "阶段", "主线", "路线"}),
        guide = Has(scope, {"攻略", "手册", "通用玩法", "一般玩法"}),
        mechanism = Has(scope, {"机制", "召唤", "前置", "生成原理", "出现条件", "怎么出现"}),
        where = Has(scope, {"位置", "在哪", "出没地点", "地点"}),
        fight = Has(scope, {"怎么打", "打法", "战斗技巧"}),
        prep = Has(scope, {"装备建议", "出装", "带什么装备"}),
        compare = Has(scope, {"比较", "对比", "两条线", "两条主线"}),
    }
    if exclude.camp or exclude.carried then exclude.materials = false end
    if next(exclude) then
        for _, value in pairs(exclude) do if value then return exclude, at end end
    end
end

function M.OnlyRead(text)
    return Has(text, {"只查", "只核实", "只看", "仅查", "仅核实"})
end

function M.Relation(text)
    return Has(text, {"还是", "比较", "对比", "相比", "比起", "哪个先", "先哪个", "哪边", "哪条先",
        "优先", "取舍", "先后", "先选"})
end

function M.Separate(text)
    return Has(text, {"分别", "各自", "各有", "各还", "各查", "各缺", "各差", "都查", "各在哪", "各需要"})
end

function M.StockComparison(text, flags)
    if not flags.materials then return end
    if Has(text, {"缺得多", "更缺", "差得多"}) then return {metric = "missing"} end
    if Has(text, {"哪个多", "哪个少", "哪个更多", "哪个更少", "更多", "更少", "哪种多", "谁多"}) then
        return {metric = flags.camp and "camp" or "carried", lowest = Has(text, {"哪个少", "更少", "哪种少"})}
    end
end

function M.OnlyGuide(text, flags)
    return Has(text, {"只问", "只想知道", "只要知道", "只想了解", "只看", "只讲", "只说", "仅介绍"})
        and (flags.guide or flags.prep or Has(text, {"攻略", "做法", "原理", "生成", "召唤"}))
        and not flags.verify
end

function M.Groups(question)
    for _, stop in ipairs({"。", "？", "！", "；", "%?", "!", ";", "[\r\n]"}) do
        question = question:gsub(stop, "\r")
    end
    local groups = {}
    for sentence in question:gmatch("[^\r]+") do
        local source = sentence
        for _, next_request in ipairs({"顺便", "另外", "同时", "再帮我", "再看看", "也帮我", "但请", "但是",
            "只想知道", "只要知道", "只查", "只看", "也请", "并帮我", "并查", "另外再", "然后查"}) do
            source = source:gsub(next_request, "\n" .. next_request)
        end
        for _, pause in ipairs({"，", ","}) do source = source:gsub(pause, "\n") end
        local clauses = {}
        for segment in source:gmatch("[^\n]+") do
            local text = segment:match("^%s*(.-)%s*$")
            if #text > 0 then
                local _, at = M.Excludes(text)
                if at and at > 1 and not Position(text, CONDITIONAL) and M.Read(text:sub(1, at - 1)).asks then
                    clauses[#clauses + 1] = {text = text:sub(1, at - 1)}
                    text = text:sub(at)
                end
                local previous = clauses[#clauses]
                if previous and previous.antecedent and not M.Excludes(text) and not M.Read(text).verify then
                    previous.text, previous.antecedent = previous.text .. "，" .. text, nil
                else
                    clauses[#clauses + 1] = {text = text, antecedent = Position(text, CONDITIONAL) == 1}
                end
            end
        end
        groups[#groups + 1] = {text = sentence, clauses = clauses}
    end
    return groups
end

return M
