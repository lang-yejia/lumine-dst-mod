local Gear = require("lumine_gear_stats")
local Durability = require("lumine_gear_durability")
local RepairData = require("lumine_gear_repair_data")
local function noop() end

local function Entity(name)
    local inst = {prefab = name, tags = {}, components = {}, listeners = {}, tasks = {},
        replica = {equippable = {SetEquipSlot = noop}, inventoryitem = {SetEquipRestrictedTag = noop, SetWalkSpeedMult = noop}}}
    function inst:IsValid() return not self.removed end
    function inst:Remove() self.removed = true end
    function inst:AddTag(tag) self.tags[tag] = true end
    function inst:RemoveTag(tag) self.tags[tag] = nil end
    function inst:HasTag(tag) return self.tags[tag] == true end
    function inst:HasAnyTag(...)
        for index = 1, select("#", ...) do
            if self:HasTag(select(index, ...)) then return true end
        end
        return false
    end
    function inst:ListenForEvent(event, fn)
        self.listeners[event] = self.listeners[event] or {}
        table.insert(self.listeners[event], fn)
    end
    function inst:PushEvent(event, data)
        for _, fn in ipairs(self.listeners[event] or {}) do fn(self, data) end
    end
    function inst:AddComponent(component) self.components[component] = require("components/" .. component)(self) end
    function inst:DoTaskInTime(_, fn)
        local task = {fn = fn, Cancel = function(self) self.cancelled = true end}
        table.insert(self.tasks, task)
        return task
    end
    function inst:Tick()
        local tasks = self.tasks
        self.tasks = {}
        for _, task in ipairs(tasks) do if not task.cancelled then task.fn() end end
    end
    function inst:GetPosition() return {x = 0, y = 0, z = 0} end
    return inst
end

local function NewGear(stats)
    local item = Entity(stats.name)
    item.components.inventoryitem = {}
    item:AddComponent("equippable")
    local equip = item.components.equippable
    equip.equipslot = EQUIPSLOTS[stats.slot or "HANDS"]
    equip.restrictedtag = stats.slot and "lumine" or nil
    equip.walkspeedmult = stats.speed
    if stats.uses then
        item:AddComponent("finiteuses")
        item.components.finiteuses:SetMaxUses(stats.uses)
        item.components.finiteuses:SetUses(stats.uses)
        item.components.weapon = {
            GetDamage = function() return stats.damage, stats.planar end,
            OnAttack = function() item.components.finiteuses:Use(1) end,
        }
    else
        item:AddComponent("armor")
        item.components.armor:InitCondition(stats.durability, stats.absorption)
    end
    Durability.Install(item, stats.name)
    return item, item.components.finiteuses or item.components.armor
end

local function NewKit(holder, n, material, data)
    data = data or RepairData.KITS[1]
    local kit = Entity(data.prefab)
    kit.components.inventoryitem = {owner = holder}
    kit.count = n
    kit.components.stackable = {
        StackSize = function() return kit.count end,
        Get = function()
            kit.count = kit.count - 1
            return kit.count == 0 and kit or Entity(kit.prefab)
        end,
    }
    kit:AddComponent("forgerepair")
    kit.components.forgerepair:SetRepairMaterial(material or data.material)
    return kit
end

local function NewOwner()
    local owner = Entity("lumine")
    owner:AddTag("player")
    owner:AddTag("lumine")
    owner.components.health = {IsDead = function() return owner.dead end}
    local inv = {items = {}, equipped = {}}
    function inv:GetNumSlots() return 3 end
    function inv:GetItemInSlot(slot) return self.items[slot] end
    function inv:GetEquippedItem(slot) return self.equipped[slot] end
    function inv:GetOverflowContainer() return self.overflow end
    function inv:Equip(item)
        local equip = item.components.equippable
        if (self.isloading and equip:IsRestricted_FromLoad(owner))
            or (not self.isloading and equip:IsRestricted(owner)) then return false end
        local old = self:Unequip(equip.equipslot)
        if old then self:GiveItem(old) end
        item.components.inventoryitem.owner = owner
        equip:Equip(owner)
        self.equipped[equip.equipslot] = item
        return true
    end
    function inv:Unequip(slot)
        local item = self.equipped[slot]
        if item then item.components.equippable:Unequip(owner) end
        self.equipped[slot] = nil
        return item
    end
    function inv:GiveItem(item)
        item.components.inventoryitem.owner = owner
        self.stowed = item
    end
    function inv:OnSave() return self.equipped end
    owner.components.inventory = inv
    owner:AddComponent("lumineautorepair")
    return owner, inv, owner.components.lumineautorepair
end

return function(test)
    require("class")
    EQUIPSLOTS = {HANDS = "hands", HEAD = "head", BODY = "body"}
    FORGEMATERIALS = {LUNARPLANT = "lunarplant"}
    SKILLTREE_EQUIPPABLE_RESTRICTED_TAGS = {}
    ProfileStatsSet = noop
    math.clamp = function(n, min, max) return math.min(max, math.max(min, n)) end

    test("all twelve items retain zero and low durability across saves and accept native manual repair", function()
        local owner, inv = NewOwner()
        for _, stats in pairs(Gear.by_name) do
            local item, durability = NewGear(stats)
            durability:SetPercent(.25)
            local low = durability:OnSave()
            durability:SetPercent(1)
            durability:OnLoad(low)
            assert(durability:GetPercent() == .25)
            durability:SetPercent(-.1)
            assert(item:IsValid() and item:HasTag("broken") and durability:GetPercent() == 0 and not inv:Equip(item))
            local saved = durability:OnSave()
            local restored, new_durability = NewGear(stats)
            new_durability:OnLoad(saved)
            assert(restored:HasTag("broken") and new_durability:GetPercent() == 0)
            local matching_kit = assert(RepairData.BY_GEAR[stats.name])
            local wrong = NewKit(owner, 1, FORGEMATERIALS.LUNARPLANT)
            local kit = NewKit(owner, 2, nil, matching_kit)
            local repairable = item.components.forgerepairable
            assert(not repairable:Repair(owner, wrong) and wrong.count == 1)
            for _, other in ipairs(RepairData.KITS) do
                if other ~= matching_kit then
                    local wrong_tier = NewKit(owner, 1, nil, other)
                    assert(not repairable:Repair(owner, wrong_tier) and wrong_tier:IsValid())
                end
            end
            assert(repairable:Repair(owner, kit) and kit.count == 1 and durability:GetPercent() == 1)
            assert(not item:HasTag("broken") and item.components.equippable.walkspeedmult == stats.speed)
            assert(not repairable:Repair(owner, kit) and kit.count == 1 and inv:Equip(item))
        end
    end)

    test("one kit goes to the body before the head and sword independent of event order", function()
        local owner, inv = NewOwner()
        local sword, uses = NewGear(Gear.swords[4])
        local head, hat = NewGear(Gear.armor[7])
        local body, armor = NewGear(Gear.armor[8])
        assert(inv:Equip(sword) and inv:Equip(head) and inv:Equip(body))
        local kit = NewKit(owner, 1, nil, RepairData.KITS[4])
        inv.items[1] = kit
        uses:SetUses(1)
        assert(sword.components.weapon:GetDamage() == Gear.swords[4].damage)
        sword.components.weapon:OnAttack()
        hat:SetCondition(0)
        armor:SetCondition(0)
        assert(sword.components.weapon:GetDamage() == 0 and armor:GetAbsorption() == nil)
        owner:Tick()
        assert(not kit:IsValid() and inv:GetEquippedItem(EQUIPSLOTS.BODY) == body and armor:GetPercent() == 1)
        assert(head:IsValid() and hat.condition == 0 and not inv:GetEquippedItem(EQUIPSLOTS.HEAD))
        assert(sword:IsValid() and uses:GetUses() == 0 and not inv:GetEquippedItem(EQUIPSLOTS.HANDS))
    end)

    test("automatic repair skips an earlier kit of the wrong tier", function()
        local owner, inv = NewOwner()
        local sword, uses = NewGear(Gear.swords[3])
        local basic = NewKit(owner, 1)
        local correct = NewKit(owner, 1, nil, RepairData.KITS[3])
        inv.items[1], inv.items[2] = basic, correct
        assert(inv:Equip(sword))
        uses:SetUses(0)
        owner:Tick()
        assert(basic:IsValid() and not correct:IsValid() and uses:GetPercent() == 1)
        assert(inv:GetEquippedItem(EQUIPSLOTS.HANDS) == sword)
    end)

    test("a tool with no weapon component loses and regains its work actions on break and repair", function()
        local owner, inv = NewOwner()
        local item = Entity("lumine_travel_multitool")
        item.components.inventoryitem = {}
        item:AddComponent("equippable")
        item:AddComponent("finiteuses")
        item:AddComponent("tool")
        local chop, mine, dig = {id = "CHOP"}, {id = "MINE"}, {id = "DIG"}
        local previous_tool_actions = TOOLACTIONS
        TOOLACTIONS = {CHOP = true, MINE = true, DIG = true}
        for _, action in ipairs({chop, mine, dig}) do item.components.tool:SetAction(action) end
        TOOLACTIONS = previous_tool_actions
        local uses = item.components.finiteuses
        uses:SetMaxUses(150)
        uses:SetUses(150)
        Durability.Install(item, item.prefab)

        local wrong = NewKit(owner, 1)
        local correct = NewKit(owner, 1, nil, RepairData.KITS[2])
        inv.items[1], inv.items[2] = wrong, correct
        assert(inv:Equip(item))
        uses:Use(151)
        assert(item:HasTag("broken") and uses:GetUses() == 0)
        assert(not item:HasAnyTag("CHOP_tool", "MINE_tool", "DIG_tool"))
        owner:Tick()
        assert(inv:GetEquippedItem(EQUIPSLOTS.HANDS) == item and uses:GetUses() == 150)
        assert(item:HasTag("CHOP_tool") and item:HasTag("MINE_tool") and item:HasTag("DIG_tool"))
        assert(wrong:IsValid() and not correct:IsValid() and not item:HasAnyTag("weapon", "lumine_sword"))
    end)

    test("the travel kit and native lunar kit cannot repair each other's equipment", function()
        local owner, inv = NewOwner()
        local sword, uses = NewGear(Gear.swords[1])
        local lunar = Entity("sword_lunarplant")
        lunar:AddComponent("finiteuses")
        lunar:AddComponent("forgerepairable")
        lunar.components.forgerepairable:SetRepairMaterial(FORGEMATERIALS.LUNARPLANT)
        lunar.components.finiteuses:SetUses(1)
        local travel_kit, lunar_kit = NewKit(owner, 1), NewKit(owner, 1, FORGEMATERIALS.LUNARPLANT)
        lunar_kit.prefab = "lunarplant_kit"
        inv.items[1] = lunar_kit
        assert(not lunar.components.forgerepairable:Repair(owner, travel_kit) and travel_kit:IsValid())
        assert(inv:Equip(sword))
        uses:SetUses(0)
        owner:Tick()
        assert(lunar_kit:IsValid() and uses:GetUses() == 0 and sword:HasTag("broken"))
        assert(not sword.components.forgerepairable:Repair(owner, lunar_kit) and lunar_kit:IsValid())
        assert(sword.components.forgerepairable:Repair(owner, travel_kit) and not travel_kit:IsValid())
    end)

    test("switch, death, removed kit and disable are rechecked before each repair", function()
        for _, case in ipairs({"switch", "death", "removed", "disable"}) do
            local owner, inv, auto = NewOwner()
            local sword, uses = NewGear(Gear.swords[1])
            local kit = NewKit(owner, 1)
            inv.items[1] = kit
            assert(inv:Equip(sword))
            uses:SetUses(0)
            local replacement
            if case == "switch" then
                replacement = NewGear(Gear.swords[2])
                assert(inv:Equip(replacement))
            elseif case == "death" then owner.dead = true
            elseif case == "removed" then inv.items[1] = nil
            else auto:SetEnabled(false) end
            owner:Tick()
            assert(kit:IsValid() and uses:GetUses() == 0 and inv:GetEquippedItem(EQUIPSLOTS.HANDS) == replacement)
        end
    end)

    test("ascending main inventory slots precede backpack and another player's kit", function()
        local owner, inv = NewOwner()
        local stranger = NewOwner()
        local backpack = Entity("backpack")
        backpack.components.inventoryitem = {owner = owner}
        local kits = {NewKit(backpack, 1), NewKit(stranger, 1), NewKit(owner, 1), NewKit(owner, 1)}
        inv.overflow = {inst = backpack, GetNumSlots = function() return 1 end, GetItemInSlot = function() return kits[1] end}
        inv.items = {kits[2], kits[3], kits[4]}
        local sword, uses = NewGear(Gear.swords[1])
        assert(inv:Equip(sword))
        uses:SetUses(0)
        owner:Tick()
        assert(not kits[3]:IsValid() and kits[4]:IsValid() and kits[1]:IsValid())
        uses:SetUses(0)
        owner:Tick()
        assert(not kits[4]:IsValid() and kits[1]:IsValid())
        uses:SetUses(0)
        owner:Tick()
        assert(not kits[1]:IsValid() and kits[2]:IsValid() and uses:GetPercent() == 1)
    end)

    test("a pending break can be saved at zero, and loading never spends a later kit", function()
        local owner, inv, auto = NewOwner()
        local sword, uses = NewGear(Gear.swords[1])
        assert(inv:Equip(sword))
        uses:SetUses(0)
        assert(inv:OnSave()[EQUIPSLOTS.HANDS] == sword and uses:OnSave().uses == 0)
        owner:Tick()
        assert(not inv:GetEquippedItem(EQUIPSLOTS.HANDS))
        auto:SetEnabled(false)
        local preference = auto:OnSave()
        auto:SetEnabled(true)
        auto:OnLoad(preference)
        assert(owner:HasTag(Durability.DISABLED_TAG))
        auto:SetEnabled(true)
        inv.items[1] = NewKit(owner, 1)
        inv.isloading = true
        assert(inv:Equip(sword))
        inv.isloading = false
        owner:Tick()
        assert(inv.items[1]:IsValid() and sword:HasTag("broken") and inv.stowed == sword)
    end)
end
