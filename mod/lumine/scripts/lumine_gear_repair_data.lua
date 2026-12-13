local Forge = require("lumine_forging_data")

local M = {
    ICON = "lumine_travel_repair_kit",
    KITS = {
        {prefab = "lumine_travel_repair_kit", rank = "I", material = "lumine_travel_gear",
            ingredients = {{"cutgrass", 2}, {"flint", 1}}},
        {prefab = "lumine_travel_repair_kit_2", rank = "II", material = "lumine_travel_gear_2",
            ingredients = {{"pigskin", 1}, {"goldnugget", 1}}, tint = {1, .87, .69, 1}},
        {prefab = "lumine_travel_repair_kit_3", rank = "III", material = "lumine_travel_gear_3",
            ingredients = {{"nightmarefuel", 1}, {"thulecite", 1}}, tint = {.72, .92, 1, 1}},
        {prefab = "lumine_travel_repair_kit_4", rank = "IV", material = "lumine_travel_gear_4",
            ingredients = {{"purebrilliance", 1}, {"horrorfuel", 1}}, tint = {.92, .70, 1, 1}},
    },
    BY_PREFAB = {},
    BY_GEAR = {},
}

for _, kit in ipairs(M.KITS) do M.BY_PREFAB[kit.prefab] = kit end

-- Reforging already specifies the tier of both sides of each upgrade.
for _, stage in ipairs(Forge.STAGES) do
    M.BY_GEAR[stage.old] = M.KITS[stage.stage - 1]
    M.BY_GEAR[stage.new] = M.KITS[stage.stage]
end

M.BY_GEAR.lumine_travel_multitool = M.KITS[2]
M.BY_GEAR.lumine_travel_multitool_refined = M.KITS[2]

return M
