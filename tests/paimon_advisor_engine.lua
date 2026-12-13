-- Isolated DST smoke check with one player. See manual/paimon-advisor.md for rendering.
local json = require("json")
local interact = GetModRPCHandler("LUMINE_ADVISOR", "interact")
local messages, markers = {}, {}
local marker_rpc = GetClientModRPC("LUMINE_ADVISOR", "marker")
local original_send = SendModRPCToClient
SendModRPCToClient = function(rpc, who, ...)
    if rpc.namespace == marker_rpc.namespace and rpc.id == marker_rpc.id then
        local _, _, _, duration = ...
        markers[who] = duration
    elseif rpc.namespace == "LUMINE_ADVISOR" then
        local session, kind, data = ...
        messages[who] = {session = session, kind = kind, payload = json.decode(data)}
    else
        return original_send(rpc, who, ...)
    end
end

local entrance = TheSim:FindFirstEntityWithTag("multiplayer_portal")
if not entrance and TheWorld:HasTag("cave") then
    for _, inst in pairs(Ents) do
        if inst.prefab == "cave_exit" then entrance = inst; break end
    end
end
local x, y, z = assert(entrance, "no world entrance found").Transform:GetWorldPosition()
local function Player(id)
    local player = assert(SpawnPrefab("lumine"))
    player.userid = id
    player.entity:SetCanSleep(false)
    player.Physics:Teleport(x, y, z)
    player.sg:GoToState("idle")
    if player.loadingprotection then player:DisableLoadingProtection() end
    return player
end

local player = Player("KU_PaimonAdvisorSolo")
local advisor = assert(player.components.lumineadvisor)
if TheWorld:HasTag("cave") then
    local LUNAR, SHADOW = "journey_lunar", "journey_shadow"
    TheWorld:DoTaskInTime(.6, function()
        assert(player._paimon).Physics:Teleport(player.Transform:GetWorldPosition())
        interact(player, "open", "", "")
        local opened = assert(messages[player.userid])
        assert(opened.kind == "open")
        advisor.checkpoints[LUNAR] = {status = "active", stage = "storm", day = TheWorld.state.cycles + 1}
        advisor.journey_cache = nil
        advisor:SetContext(SHADOW)
        interact(player, "analyze", opened.session, "先不回地表，两条主线怎么准备")
        local reply = assert(messages[player.userid])
        assert(reply.kind == "answer" and reply.payload.comparison and reply.payload.view.id == SHADOW)
        assert(reply.payload.text:find("在档案馆准备星象探测仪", 1, true))
        assert(reply.payload.text:find("月亮线需到地表核实", 1, true))
        local detector = assert(SpawnPrefab("archive_resonator_item"))
        assert(player.components.inventory:GiveItem(detector))
        TheWorld:DoTaskInTime(.25, function()
            interact(player, "ask", opened.session, "哪一条主线先做")
            reply = assert(messages[player.userid])
            assert(reply.kind == "answer" and not reply.payload.text:find("准备星象探测仪", 1, true))
            SendModRPCToClient = original_send
            print("LUMINE_QA_PAIMON_ADVISOR_CAVE_PASS")
        end)
    end)
    return
end
local camp = assert(SpawnPrefab("lumine_advisor_camp"))
camp.Transform:SetPosition(x + 1, y, z)
camp:PushEvent("onbuilt", {builder = player})
assert(advisor:CampMarker() == camp)

local chest = assert(SpawnPrefab("treasurechest"))
chest.Transform:SetPosition(x + 2, y, z)
local scale = assert(SpawnPrefab("dragon_scales"))
assert(chest.components.container:GiveItem(scale))
local id = "dragonfly_record"
assert(advisor:View(id).step == "challenge_boss")
player.components.luminejourney:Complete("dragonfly")
assert(advisor:View(id).step == "retrieve_camp")
local deerclops = advisor:View("deerclops_record")
assert(deerclops.step == "challenge_boss" and deerclops.facts.ingredients[1].id == "deerclops_eyeball")
advisor:Track(id)

TheWorld:DoTaskInTime(.6, function()
    assert(player._paimon, "advisor entry uses the existing companion lifecycle")
    player._paimon.Physics:Teleport(player.Transform:GetWorldPosition())
    interact(player, "open", "", "")
    local opened = messages[player.userid]
    assert(opened.kind == "open")
    interact(player, "point", opened.session, "", 0, opened.payload.revision)
    assert(markers[player.userid] > 0)

    local taken = assert(chest.components.container:RemoveItemBySlot(1))
    taken.Transform:SetPosition(x + 24, y, z)
    TheWorld:DoTaskInTime(.6, function()
        assert(markers[player.userid] == 0 and advisor:View(id).step == "find_evidence")
        interact(player, "open", "", "")
        local current = messages[player.userid]
        local revision = current.payload.revision
        interact(player, "declare", current.session, "dragon_scales", 1, revision)
        assert(advisor:View(id).step == "retrieve_declared")
        TheWorld:DoTaskInTime(.25, function()
            interact(player, "track", current.session, id, 0, messages[player.userid].payload.revision)
            assert(advisor.goal == id and advisor.declared[id].dragon_scales == 1)
            local restored = assert(SpawnSaveRecord(player:GetSaveRecord()))
            local loaded = assert(restored.components.lumineadvisor)
            assert(loaded.goal == id and loaded.declared[id].dragon_scales == 1)
            assert(not loaded.session)
            restored:Remove()
            local old_marker = camp
            old_marker:Remove()
            assert(not advisor:CampMarker())

            local LUNAR, SHADOW = "journey_lunar", "journey_shadow"
            local function Ask(mode, text, check)
                TheWorld:DoTaskInTime(.25, function()
                    interact(player, mode, current.session, text)
                    local result = assert(messages[player.userid])
                    assert(result.kind == "answer")
                    check(result.payload)
                end)
            end
            advisor:SetContext(LUNAR)
            Ask("ask", "暗影主线走哪条路进暗影中庭", function(reply)
                assert(not reply.comparison and reply.view.id == SHADOW and advisor.goal == id)
                advisor:SetContext(LUNAR)
                advisor.checkpoints[SHADOW] = {status = "active", stage = "weaver", day = TheWorld.state.cycles + 1}
                advisor.journey_cache = nil
                Ask("analyze", "双线先做哪个", function(compare)
                    assert(compare.comparison and compare.view.id == LUNAR)
                    local prep = "在地表准备暗影中庭"
                    assert(compare.text:find(prep, 1, true))
                    local heart = assert(SpawnPrefab("shadowheart"))
                    assert(player.components.inventory:GiveItem(heart))
                    Ask("ask", "哪一条主线先走", function(carrying)
                        assert(carrying.comparison and not carrying.text:find(prep, 1, true))
                        player.components.inventory:DropItem(heart)
                        Ask("ask", "哪一条主线先走", function(dropped)
                            assert(dropped.text:find(prep, 1, true) and advisor.goal == id)
                            SendModRPCToClient = original_send
                            print("LUMINE_QA_PAIMON_ADVISOR_PASS")
                        end)
                    end)
                end)
            end)
        end)
    end)
end)
