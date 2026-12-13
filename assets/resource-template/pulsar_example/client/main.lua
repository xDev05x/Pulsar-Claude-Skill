local Config = load(LoadResourceFile(GetCurrentResourceName(), "config/shared.lua"))()

local function buildMenu()
	local menu = {}
	for _, item in ipairs(Config.Items) do
		table.insert(menu, {
			icon = "basket-shopping",
			text = "Buy " .. item,
			event = "Example:Client:Buy",
			data = { item = item },
			minDist = 2.0,
		})
	end
	return menu
end

AddEventHandler("Characters:Client:Spawn", function()
	local z = Config.Zone
	plsr.Targeting.Zones:AddBox(z.id, "basket-shopping", z.coords, z.length, z.width, {
		heading = z.heading,
		minZ = z.minZ,
		maxZ = z.maxZ,
	}, buildMenu(), 2.0, true)
	plsr.Targeting.Zones:Refresh()
end)

AddEventHandler("Characters:Client:Logout", function()
	plsr.Targeting.Zones:RemoveZone(Config.Zone.id)
end)

-- Targeting fires (entityData, optionData)
AddEventHandler("Example:Client:Buy", function(entityData, data)
	plsr.Progress:Progress({
		name = "example_buy",
		duration = 1500,
		label = "Buying",
		canCancel = true,
		controlDisables = {
			disableMovement = true,
			disableCarMovement = true,
			disableMouse = false,
			disableCombat = true,
		},
	}, function(wasCancelled)
		if wasCancelled then
			return
		end
		plsr.Callbacks:ServerCallback("Example:Buy", { item = data.item }, function(ok)
			if ok then
				plsr.Notification:Success("Purchased " .. data.item)
			end
		end)
	end)
end)
