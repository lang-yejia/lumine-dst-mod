local Screen = require("widgets/screen")
local Widget = require("widgets/widget")
local Image = require("widgets/image")
local Text = require("widgets/text")
local Templates = require("widgets/redux/templates")
local Durability = require("lumine_gear_durability")

local KeybindScreen = Class(Screen, function(self, keys, cycle, owner, set_auto_repair)
    Screen._ctor(self, "LumineKeybindScreen")
    self.root = self:AddChild(Widget("root"))
    self.root:SetHAnchor(ANCHOR_MIDDLE)
    self.root:SetVAnchor(ANCHOR_MIDDLE)
    self.root:SetScaleMode(SCALEMODE_PROPORTIONAL)
    local bg = self.root:AddChild(Image("images/global.xml", "square.tex"))
    bg:SetSize(530, 303)
    bg:SetTint(.10, .13, .16, .97)
    bg:SetClickable(false)
    local title = self.root:AddChild(Text(TITLEFONT, 28, "莹 · 按键与装备设置"))
    title:SetPosition(0, 119)
    local hint = self.root:AddChild(Text(BODYTEXTFONT, 18, "点击按键循环选择，按键设置保存在本机"))
    hint:SetPosition(0, 81)
    self.labels = {}
    for slot = 1, 3 do
        local x = (slot - 2) * 155
        local label = self.root:AddChild(Text(BODYTEXTFONT, 20, ""))
        label:SetPosition(x, 39)
        self.labels[slot] = label
        local button = self.root:AddChild(Templates.StandardButton(function()
            cycle(slot)
            self:Refresh(keys)
        end, "", {125, 42}))
        button:SetPosition(x, -9)
        self.labels[slot].button = button
    end
    self.owner = owner
    self.repair_button = self.root:AddChild(Templates.StandardButton(function()
        set_auto_repair(owner:HasTag(Durability.DISABLED_TAG))
    end, "", {224, 37}))
    self.repair_button:SetPosition(0, -64)
    local close = self.root:AddChild(Templates.StandardButton(function()
        TheFrontEnd:PopScreen(self)
    end, "完成", {120, 36}))
    close:SetPosition(0, -121)
    self:Refresh(keys)
    self:OnUpdate()
    self:StartUpdating()
end)

function KeybindScreen:OnUpdate()
    local disabled = self.owner:HasTag(Durability.DISABLED_TAG)
    if self.auto_repair_disabled ~= disabled then
        self.auto_repair_disabled = disabled
        self.repair_button:SetText(disabled and "装备自动修补 · 关闭" or "装备自动修补 · 开启")
    end
end

function KeybindScreen:Refresh(keys)
    for slot = 1, 3 do
        self.labels[slot]:SetString(slot == 3 and "风之翼" or "技能 " .. slot)
        self.labels[slot].button:SetText(keys[slot])
    end
end

function KeybindScreen:OnControl(control, down)
    if KeybindScreen._base.OnControl(self, control, down) then return true end
    if not down and control == CONTROL_CANCEL then
        TheFrontEnd:PopScreen(self)
        return true
    end
end

return KeybindScreen
