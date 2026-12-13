local Widget = require("widgets/widget")
local Image = require("widgets/image")

local Marker = Class(Widget, function(self, owner, x, y, z, duration)
    Widget._ctor(self, "LumineAdvisorMarker")
    self.owner, self.x, self.y, self.z = owner, x, y, z
    self.remaining = duration
    self:SetClickable(false)
    self.arrow = self:AddChild(Image("images/ui.xml", "arrow_right.tex"))
    self.arrow:SetSize(48, 48)
    self.arrow:SetTint(.95, .77, .25, 1)
    self.arrow:SetClickable(false)
    self.inst:ListenForEvent("onremove", function()
        if owner._lumine_advisor_marker == self then owner._lumine_advisor_marker = nil end
    end)
    self:UpdateWhilePaused(false)
    self:StartUpdating()
    self:OnUpdate(0)
end)

function Marker:Finish()
    if self.owner._lumine_advisor_marker == self then self.owner._lumine_advisor_marker = nil end
    self:Kill()
end

function Marker:OnUpdate(dt)
    self.remaining = self.remaining - (dt or 0)
    if self.remaining <= 0 or not self.owner:IsValid() or self.owner:HasTag("playerghost") then
        self:Finish()
        return
    end
    local x, y = TheSim:GetScreenPos(self.x, self.y + .7, self.z)
    local width, height = TheSim:GetScreenSize()
    local sx = math.max(48, math.min(width - 48, x))
    local sy = math.max(48, math.min(height - 48, y + 38))
    self:SetPosition(sx, sy)
    self.arrow:SetRotation(-math.atan2(y - sy, x - sx) * 180 / math.pi)
end

return {
    Show = function(owner, x, y, z, duration)
        if owner._lumine_advisor_marker then owner._lumine_advisor_marker:Finish() end
        if duration > 0 and owner.HUD.under_root then
            owner._lumine_advisor_marker = owner.HUD.under_root:AddChild(Marker(owner, x, y, z, duration))
        end
    end,
}
