-- Loaded only by check-paimon-integrated.py in an offline, disposable dedicated shard.
local json = require("json")
local rpc = assert(GetModRPCHandler("LUMINE_ADVISOR", "interact"))
local entrance = assert(TheSim:FindFirstEntityWithTag("multiplayer_portal"))
local x,y,z = entrance.Transform:GetWorldPosition()
local p = assert(SpawnPrefab("lumine"))
p.userid = "KU_PaimonDisposable"
p.entity:SetCanSleep(false)
p.Physics:Teleport(x,y,z)
p.sg:GoToState("idle")
if p.loadingprotection then p:DisableLoadingProtection() end
local state, inv = assert(p.components.lumineadvisor), p.components.inventory
local original, messages = SendModRPCToClient, {}
local function later(fn) TheWorld:DoTaskInTime(.45, fn) end
local function start()
    -- No graphical host exists on a null renderer. Substitute only the owner and client sink.
    ThePlayer, AllPlayers = p, {p}
    SendModRPCToClient = function(id, who, session, kind, data, ...)
        if id.namespace == "LUMINE_ADVISOR" and who == p.userid then
            messages[kind] = json.decode(data)
        else return original(id, who, session, kind, data, ...) end
    end
    assert(p._paimon).Physics:Teleport(x,y,z)
    rpc(p,"open","","")
    assert(messages.open and messages.open.analysis_available)
    local function request(key, value, amount, seq)
        rpc(p,key,state.session,value,amount or 0,state.revision,seq or 0)
    end
    local function stock(n)
        local stack = SpawnPrefab("fossil_piece")
        stack.components.stackable:SetStackSize(n)
        return stack
    end
    local function ask(seq, done)
        messages.bridge = nil
        request("agent",seq == 5 and "克劳斯" or "召唤远古织影者需要哪些材料？",0,seq)
        assert(state.agent_job)
        local changed = false
        local function wait()
            if seq == 3 and not changed and state.agent_job and state.agent_job.rows.fossil_piece then
                inv:ConsumeByName("fossil_piece",1)
                changed = true
            end
            if not messages.bridge then return TheWorld:DoTaskInTime(.05, wait) end
            local data = messages.bridge
            print("PAIMON_V6_REPLY",seq,json.encode(data))
            assert(data.request_seq == seq)
            later(function() done(data) end)
        end
        wait()
    end
    assert(inv:GiveItem(stock(5)))
    local camp = SpawnPrefab("lumine_advisor_camp")
    camp.Transform:SetPosition(x+1,y,z)
    camp:PushEvent("onbuilt", {builder=p})
    assert(state:CampMarker() == camp)
    local chest = SpawnPrefab("treasurechest")
    chest.Transform:SetPosition(x+2,y,z)
    assert(chest.components.container:GiveItem(stock(3)))
    local function close(data)
        assert(data.query_answer.pages[1].source == "克劳斯" and state.agent_sources[1] == "boss/klaus")
        request("agent","召唤远古织影者",0,6)
        local job = assert(state.agent_job)
        request("close","")
        assert(not state.agent_job and not state.session)
        later(function()
            assert(messages.bridge.request_seq == 5)
            print("PAIMON_V6_ENGINE_OK")
        end)
    end
    local function stale(data)
        assert(data.agent == "物资已变" and not data.query_answer)
        camp:Remove()
        ask(4, function(unknown)
            assert(unknown.query_answer.pages[1].text:find("化石碎片 · 随身 7，营地待核实",1,true))
            ask(5, close)
        end)
    end
    local function taken(data)
        local text = data.query_answer.pages[1].text
        assert(text:find("化石碎片 · 随身 8，营地 0，需求 8，数量足够",1,true))
        request("agent_memory","save",1)
        assert(messages.agent_memory.confirm and not state.agent_memory)
        later(function()
            request("agent_memory","confirm")
            local saved = state:OnSave()
            assert(saved.agent_memory.goal == "shadow/weaver")
            state.agent_memory = nil
            state:OnLoad(saved)
            assert(state.agent_memory.goal == "shadow/weaver")
            later(function() ask(3, stale) end)
        end)
    end
    later(function()
        ask(1, function(data)
            assert(state.agent_sources[1] == "shadow/weaver")
            assert(data.query_answer.pages[1].text:find("化石碎片 · 随身 5，营地 3，需求 8，按清单还差 3，可回营取 3",1,true))
            assert(inv:GiveItem(chest.components.container:RemoveItemBySlot(1)))
            ask(2, taken)
        end)
    end)
end
later(start)
return true
