local F = {}

local arena_stage = {PEARLMAP = 1, PEARLMOVE = 1, TURF = 2, CONSTRUCT = 3, LEVER = 4, BOSS = 4, BOSSCOOLDOWN = 3}
local organs = {"atrium_ritual_organ_bat", "atrium_ritual_organ_rocky", "atrium_ritual_organ_worm"}

local function Carried(player, prefab)
    local inventory = player.components.inventory
    return inventory and inventory:Has(prefab, 1, false)
end

local function IsLive(entity)
    return entity and entity:IsValid()
end

function F.IsRobotDefeat(world, victim)
    local arena = world.components.wagpunk_arena_manager
    return victim.prefab == "wagboss_robot" and arena and arena.GetStateString and arena.wagboss == victim
        and arena:GetStateString() == "BOSS" and victim.components.health
        and victim.components.health:IsDead() or false
end

function F.ReadWorld(world, owner, in_caves)
    local facts = {}
    local components = world.components
    local advisor = components.lumineadvisorworld
    local flags = advisor and advisor.journey or {}
    local journal = owner.components.luminejourney
    local function Experienced(id)
        return journal and ((journal.experienced or {})[id] or (journal.done or {})[id])
    end
    if in_caves or Experienced("cave") then facts.cave_access = "cave" end
    if Experienced("ancient_altar") then facts.ancient_site = "journal" end
    if Experienced("lunar") then facts.lunar_island = "journal" end

    local shard = world.shard
    local charlie = shard and shard.components and shard.components.shard_charlieinfo
    if charlie and charlie.IsCharlieDefeated and charlie:IsCharlieDefeated() then
        facts.shadow_complete = "charlie_tracker"
    elseif flags.shadow_complete then
        facts.shadow_complete = "shadow_final_event"
    end
    local tracker = components.wagboss_tracker
    if tracker and tracker.IsWagbossDefeated and tracker:IsWagbossDefeated() then facts.lunar_complete = "wagboss_tracker" end
    if flags.lunar_robot or facts.lunar_complete then facts.lunar_robot = "robot_death" end

    if not in_caves then
        local storm = components.moonstormmanager
        local net = world.net
        local moonstorms = net and net.components and net.components.moonstorms
        if moonstorms and moonstorms.GetMoonstormNodes and next(moonstorms:GetMoonstormNodes() or {}) then
            facts.lunar_storm = "moonstorm"
        end
        if Experienced("alterguardian_phase3") then facts.lunar_champion = "journal" end
        if storm and storm.GetCelestialChampionsKilled and storm:GetCelestialChampionsKilled() > 0 then
            facts.lunar_champion = "champion_tracker"
        end
        local rifts = components.riftspawner
        if rifts and rifts.GetLunarRiftsEnabled and rifts:GetLunarRiftsEnabled() then facts.lunar_rift = "rift_enabled" end
        local mutations = components.lunarriftmutationsmanager
        if mutations and mutations.HasDefeatedAllMutations and mutations:HasDefeatedAllMutations() then
            facts.lunar_mutations = "mutation_tracker"
        end
        local arena = components.wagpunk_arena_manager
        if arena and arena.GetStateString then
            local stage = arena:GetStateString()
            local phase = arena_stage[stage] or 0
            if phase >= 1 or (mutations and mutations.IsTaskCompleted and mutations:IsTaskCompleted()) then
                facts.lunar_project = "arena"
            end
            if stage == "PEARLMOVE" then facts.lunar_moving = "arena" end
            if phase >= 2 then facts.lunar_floor = "arena" end
            if phase >= 3 then facts.lunar_construct = "arena" end
            if phase >= 4 then facts.lunar_lever = "arena" end
            if stage == "BOSSCOOLDOWN" then facts.lunar_cooldown = "arena" end
            if stage == "CONSTRUCT" and arena.spawnedguardian then facts.lunar_revenant = "arena" end
            if stage == "TURF" and world.Map and WORLD_TILES and TILE_SCALE
                and arena.storedx_pearl and arena.storedz_pearl and arena.TILESPOTS then
                local remaining = 0
                for _, offset in ipairs(arena.TILESPOTS) do
                    local x = arena.storedx_pearl + offset[1] * TILE_SCALE
                    local z = arena.storedz_pearl + offset[2] * TILE_SCALE
                    if world.Map:GetTileAtPoint(x, 0, z) ~= WORLD_TILES.WAGSTAFF_FLOOR then
                        remaining = remaining + 1
                    end
                end
                facts.lunar_tiles_remaining = remaining
            end
            local boss = arena.wagboss
            if stage == "BOSS" and IsLive(boss) and
                (boss.prefab == "alterguardian_phase4_lunarrift"
                or (facts.lunar_robot and boss.prefab == "wagboss_robot" and boss.components.health
                    and boss.components.health:IsDead())) then
                facts.lunar_scion = "active_scion"
            end
        end
    elseif advisor then
        for gate in pairs(advisor.journey_sites.atrium_gate) do
            if IsLive(gate) then
                if owner:GetDistanceSqToInst(gate) <= 30 * 30 or flags.shadow_gate then
                    facts.shadow_gate = "discovered_gate"
                end
                local cutscene = gate.components.charliecutscene
                if cutscene and cutscene.IsGateRepaired and cutscene:IsGateRepaired() then facts.shadow_repaired = "gate_repaired" end
                if gate.IsVaultKeySocketed and gate:IsVaultKeySocketed() then facts.shadow_ritual = "vault_key_socketed" end
                if gate.GetRitualState and gate.RITUAL_STATES and gate:GetRitualState() >= gate.RITUAL_STATES.ACTIVE then
                    facts.shadow_offerings = "ritual_active"
                end
                local tracked = gate.components.entitytracker
                for index = 1, #organs do
                    local marking = tracked and tracked:GetEntity("ritualmarking" .. index)
                    local item = marking and marking.item
                    if IsLive(item) then
                        facts.placed_offerings = facts.placed_offerings or {}
                        facts.placed_offerings[item.prefab] = true
                    end
                end
            end
        end
        if Experienced("stalker_atrium") then facts.shadow_weaver = "journal" end
        for trial in pairs(advisor.journey_sites.charlie_boss_trial) do
            local tracked = IsLive(trial) and trial.components.entitytracker
            local boss = tracked and tracked:GetEntity("charlie_boss")
            if IsLive(boss) and boss.prefab == "shrouden" and boss.IsInArena and boss:IsInArena() then
                facts.shadow_arena = "arena"
                if boss.components.health and boss.components.health:IsDead() then facts.shadow_eye = "awaiting_eye" end
                break
            end
        end
    end
    return facts
end

function F.Inventory(facts, owner)
    if Carried(owner, "vault_key") then facts.vault_key_carried = "inventory" end
    if Carried(owner, "archive_resonator_item") then facts.detector_carried = "inventory" end
    if Carried(owner, "shadowheart") then facts.shadowheart_carried = "inventory" end
    local journal = owner.components.luminejourney
    for _, id in ipairs({"dragonfly", "deerclops"}) do
        local evidence = id == "dragonfly" and "dragon_scales" or "deerclops_eyeball"
        if journal and journal.experienced[id] and not journal.done[id] and Carried(owner, evidence) then
            facts[id .. "_evidence"] = "inventory"
        end
    end
    for _, prefab in ipairs(organs) do
        if not (facts.placed_offerings and facts.placed_offerings[prefab]) and not Carried(owner, prefab) then return end
    end
    facts.shadow_offerings = facts.shadow_offerings or "offerings_ready"
end

return F
