local J = {VERSION = 1, DEFAULT = "journey_lunar"}

J.ORDER = {"journey_lunar", "journey_shadow"}
J.GOALS = {
    journey_lunar = {title = "战争瓦器人", tab = "月亮主线", route = "lunar",
        aliases = {"月亮主线", "月亮线", "月亮路线", "战争瓦器人", "战争瓦气人", "瓦器人", "天体后裔", "warbot"}},
    journey_shadow = {title = "暗影憎恶", tab = "暗影主线", route = "shadow",
        aliases = {"暗影主线", "暗影线", "暗影路线", "暗影女王", "暗影憎恶", "暗影憎恨", "shrouden"}},
}

local function Node(id, guide, title, text, options)
    local node = options or {}
    node.id, node.guide, node.title, node.text = id, guide, title, text
    return node
end

-- Each edge accepts a directly observed result or a stronger, later prerequisite.
-- An earlier checkpoint and self-reported materials never satisfy an edge.
local common = Node("cave_access", nil, "准备第一次下洞", "先备好照明和食物，再从洞穴入口下洞。",
    {open = "caves", done = {"cave_access"}})

J.GRAPH = {
    lunar = {
        Node("island", "find_island", "踏上月岛", "先备船寻找月岛，实地确认能围成三角形的天体裂隙。",
            {done = {"lunar_island", "lunar_storm", "lunar_champion", "lunar_rift", "lunar_mutations", "lunar_project"}}),
        common,
        Node("storm", "triangle", "汇合三座天体祭坛", "按手册汇合月岛、档案馆和隐士岛三路前置。等三座祭坛引出月亮风暴。",
            {done = {"lunar_storm", "lunar_champion", "lunar_rift", "lunar_mutations", "lunar_project"}}),
        Node("champion", "wagstaff", "接续风暴实验", "保护瓦格斯塔夫的实验，建成虹吸器，再击败天体英雄。",
            {done = {"lunar_champion", "lunar_rift", "lunar_mutations", "lunar_project"}}),
        Node("rift", "rift", "开启月亮裂隙", "带启迪碎片到瓦格斯塔夫的实验设备，按手册开启裂隙。",
            {done = {"lunar_rift", "lunar_mutations", "lunar_project"}, items = {{"alterguardianhatshard", 1}}}),
        Node("mutations", "mutations", "完成月亮变异首领调查", "击败变异巨鹿、熊獾和座狼，领取安全脉冲容器。",
            {done = {"lunar_project"}}),
        Node("relocate", "relocate", "帮助珍珠搬迁", "准备覆盖猴岛的地图卷，把搬迁地图交给珍珠，随后回到原隐士岛。",
            {done = {"lunar_floor", "lunar_construct", "lunar_lever"}, items = {{"mapscroll", 1}}}),
        Node("floor", "floor", "铺设竞技场基底", "在原隐士岛工作站制作扩展器，沿标记铺满竞技场。",
            {done = {"lunar_construct", "lunar_lever"}}),
        Node("cages", "cages", "交付幻灵并收纳天体仇灵", "交付六个装填捕获器，击败天体仇灵后用空捕获器收纳并交付。",
            {done = {"lunar_lever"}, items = {{"gestalt_cage", 1}}}),
        Node("robot", "robot", "挑战战争瓦器人", "按原隐士岛选择器启动战斗，准备护甲、治疗和走位空间。"),
    },
    shadow = {
        common,
        Node("gate", "gate", "找到档案与暗影中庭", "进入遗迹后寻找连接暗影中庭的大触手，靠近远古大门以核实阶段。",
            {done = {"shadow_gate", "shadow_weaver", "shadow_repaired", "shadow_ritual", "shadow_arena"}}),
        Node("weaver", "weaver", "准备并击败远古织影者", "取得远古钥匙、八块化石和暗影中庭，夜间启动大门前的骨架。",
            {done = {"shadow_weaver", "shadow_repaired", "shadow_ritual", "shadow_arena"},
                items = {{"atrium_key", 1}, {"fossil_piece", 8}, {"shadowheart", 1}}}),
        Node("repair", "repair", "修复远古大门", "向第一只召唤之手提交五块绝望石，等待查理修复大门。",
            {done = {"shadow_repaired", "shadow_ritual", "shadow_arena"}, items = {{"dreadstone", 5}}}),
        Node("vault", "sanctum_key", "取得圣所钥石", "从档案馆进入圣所，完成钥石房的试炼和插槽。",
            {done = {"vault_key_carried", "shadow_ritual", "shadow_arena"}, items = {{"vault_key", 1}}}),
        Node("ritual", "ritual", "用钥石开启祭品仪式", "带钥石回到大门，按手册交给第二只召唤之手。",
            {done = {"shadow_ritual", "shadow_arena"}, items = {{"vault_key", 1}}}),
        Node("organs", "friend", "搜集三件仪式祭品", "用暗影香炉引导友方织影者腐化活目标，取得枯萎喉头、钳爪和内脏。",
            {done = {"shadow_offerings", "shadow_arena"},
                items = {{"atrium_ritual_organ_bat", 1}, {"atrium_ritual_organ_rocky", 1}, {"atrium_ritual_organ_worm", 1}}}),
        Node("queen", "queen", "提交祭品并迎战暗影女王", "把三件祭品放进大门旁的三个仪式圆圈，保留后续战斗需要的防具。",
            {done = {"shadow_arena"}}),
        Node("abomination", "abomination", "完成暗影憎恶战斗", "从裂隙进入战场，击败暗影憎恶后踩下残留眼睛，直至原版开出返程出口。"),
    },
}

local cross_shard = {
    lunar = Node("return_surface", "find_island", "回地表核实月亮主线", "地表的原版竞技场状态需要在地表核实。"),
    shadow = Node("enter_cave", "gate", "下洞核实暗影主线", "前往洞穴核实远古大门和仪式进度。", {open = "caves"}),
}
local shadowheart = Node("shadowheart_surface", "atrium", "在地表准备暗影中庭", "新月夜挑战暗影棋子，带暗影中庭回洞穴组装织影者骨架。",
    {items = {{"shadowheart", 1}}})
local detector = Node("detector_cave", "detector", "在档案馆准备星象探测仪", "此阶段可在洞穴先解读档案馆知识、制作探测仪，再回地表寻找圣所碎片。",
    {items = {{"archive_resonator_item", 1}}})
local scion = Node("scion", "scion", "可继续挑战天体后裔", "瓦器人机体已击败。继续迎战天体后裔可解锁原版复战配方。")
local eye = Node("eye", "abomination", "踩下残留眼睛", "暗影憎恶已进入最后阶段。踩下场内残留眼睛，等待返程出口开启。")
local variants = {
    mutations = {fact = "lunar_mutations", node = Node("sparkark", "mutations", "领取安全脉冲容器",
        "三种变异首领已击败。领取瓦格斯塔夫的安全脉冲容器，再推进隐士岛工程。")},
    relocate = {fact = "lunar_moving", node = Node("moving", "relocate", "等待珍珠完成搬迁",
        "搬迁地图已提交。等珍珠搬离后，返回原隐士岛的工作站。")},
    cages = {fact = "lunar_revenant", node = Node("revenant", "revenant", "收纳天体仇灵",
        "前几只幻灵已交付。击败天体仇灵，用空捕获器收纳遗留幻灵并交付。", {items = {{"gestalt_cage", 1}}})},
}
local cooldown = Node("cooldown", "robot", "等待瓦器人竞技场复位", "本次战斗已中断。等待竞技场恢复，再按原版流程重新挑战。")
local NOTICES = {
    light = {id = "light", goal = "caves", text = "下洞前备好可用的随身照明。"},
    food = {id = "food", goal = "caves", text = "下洞前补充可携带的食物。"},
    workshop = {id = "workshop", goal = "upgrade", text = "精制折叠工具已有可核实的制作机会。"},
    dragonfly = {id = "dragonfly", goal = "dragonfly_record", text = "身上已有亲历龙蝇战的鳞片，可以交给派蒙收录。"},
    deerclops = {id = "deerclops", goal = "deerclops_record", text = "身上已有亲历巨鹿战的眼球，可以交给派蒙收录。"},
    ruins = {id = "ruins", goal = "ruins", text = "刚进入洞穴。遗迹科技可同时帮助两条主线。"},
    siege = {id = "siege", goal = "journey_shadow", text = "圣所钥石已在身上，可查看暗影主线的仪式准备。"},
    lunar = {id = "lunar", goal = "journey_lunar", text = "瓦格斯塔夫已推进隐士岛工程，可查看当前阶段。"},
}
J.NOTICES = NOTICES

function J.Plan(id, facts, in_caves, previous)
    local route = J.GOALS[id].route
    local confirmed = facts[route .. "_complete"]
    if confirmed then
        return {status = "complete", source = confirmed, route = route}
    end
    -- Native shadow victory syncs across shards. Missing state on another shard is unknown.
    local remote = (route == "lunar") == in_caves
    if remote then
        local node = cross_shard[route]
        if previous and previous.stage == "storm" and route == "lunar" and not facts.detector_carried then
            node = detector
        elseif previous and previous.stage == "weaver" and route == "shadow" and not facts.shadowheart_carried then
            node = shadowheart
        end
        return {status = "remote", node = node, route = route, previous = previous,
            preparation = node ~= cross_shard[route] and node.id or nil}
    end
    if route == "shadow" and facts.shadow_eye then
        return {status = "active", node = eye, source = facts.shadow_eye, route = route}
    end
    if route == "lunar" and facts.lunar_scion then
        return {status = "aftermath", node = scion, source = facts.lunar_scion, route = route}
    end
    if route == "lunar" and facts.lunar_cooldown then
        return {status = facts.lunar_robot and "robot_defeated" or "active", node = cooldown,
            source = facts.lunar_cooldown, route = route}
    end
    local last
    for _, node in ipairs(J.GRAPH[route]) do
        local verified = node == common and route == "lunar" and
            (facts.lunar_storm or facts.lunar_champion or facts.lunar_rift or facts.lunar_mutations or facts.lunar_project)
        for _, fact in ipairs(node.done or {}) do
            if facts[fact] then verified = facts[fact]; break end
        end
        if not verified then
            local status = route == "lunar" and facts.lunar_robot and "robot_defeated" or "active"
            local variant = route == "lunar" and variants[node.id]
            if variant and facts[variant.fact] then
                return {status = status, node = variant.node, route = route, source = facts[variant.fact]}
            end
            return {status = status, node = node, route = route, source = last}
        end
        last = verified
    end
end

function J.StageTitle(route, id)
    if route == "lunar" then
        if id == scion.id then return scion.title end
        if id == cooldown.id then return cooldown.title end
    end
    if route == "shadow" and id == eye.id then return eye.title end
    if route == "lunar" then
        for _, variant in pairs(variants) do
            if variant.node.id == id then return variant.node.title end
        end
    end
    for _, node in ipairs(J.GRAPH[route] or {}) do
        if node.id == id then return node.title end
    end
end

function J.Opportunity(id, plan, facts, state, dismissed)
    if state.ghost or state.combat or state.quiet or state.paused or not plan then return end
    local node = plan.node and plan.node.id
    local needs_cave = node == "cave_access" or node == "enter_cave"
    local active = plan.status == "active" or plan.status == "remote" or plan.status == "robot_defeated"
    local candidates = {
        light = active and needs_cave and not state.has_light,
        food = active and needs_cave and not state.has_food,
        ruins = active and id == "journey_shadow" and node == "gate" and not facts.ancient_site and state.has_light,
        workshop = active and facts.upgrade_ready,
        dragonfly = facts.dragonfly_evidence,
        deerclops = facts.deerclops_evidence,
        siege = id == "journey_lunar" and facts.vault_key_carried and not facts.shadow_complete,
        lunar = id == "journey_shadow" and facts.lunar_project and not facts.lunar_complete,
    }
    for _, key in ipairs({"light", "food", "ruins", "workshop", "dragonfly", "deerclops", "siege", "lunar"}) do
        if candidates[key] and not dismissed[key] then return NOTICES[key] end
    end
end

return J
