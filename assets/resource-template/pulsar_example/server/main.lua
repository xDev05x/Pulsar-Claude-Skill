local Config = load(LoadResourceFile(GetCurrentResourceName(), "config/shared.lua"))()
local ServerConfig = load(LoadResourceFile(GetCurrentResourceName(), "config/server.lua"))()

local _lastPurchase = {} -- [source] = os.time()

-- Public API for other resources: plsr.Example:GetPurchaseCount(stateId)
local _purchases = {}
EXAMPLE = {
	GetPurchaseCount = function(self, stateId)
		return _purchases[stateId] or 0
	end,
}

AddEventHandler("Proxy:Shared:RegisterReady", function()
	exports["pulsar_core"]:RegisterComponent("Example", EXAMPLE)
end)

CreateThread(function()
	-- Seed a default on new characters (merged into the character document)
	plsr.Middleware:Add("Characters:Creating", function(source, cData)
		return { { ExamplePurchases = 0 } }
	end)

	plsr.Middleware:Add("Characters:Spawning", function(source)
		local char = plsr.Fetch:CharacterSource(source)
		if char then
			_purchases[char:GetData("SID")] = char:GetData("ExamplePurchases") or 0
		end
	end)

	-- Client asks to buy; the server decides price, checks cash, grants the item
	plsr.Callbacks:RegisterServerCallback("Example:Buy", function(source, data, cb)
		local char = plsr.Fetch:CharacterSource(source)
		if not char or type(data) ~= "table" then
			return cb(false)
		end

		-- whitelist: only items with a server-side price exist; the client only picks which one
		local itemName = data.item
		local price = ServerConfig.Prices[itemName]
		if not price then
			return cb(false)
		end

		local now = os.time()
		if _lastPurchase[source] and now - _lastPurchase[source] < ServerConfig.Cooldown then
			return cb(false)
		end
		_lastPurchase[source] = now

		if not plsr.Wallet:Modify(source, -price) then
			plsr.Execute:Client(source, "Notification", "Error", "Not enough cash")
			return cb(false)
		end

		local sid = char:GetData("SID")
		plsr.Inventory:AddItem(sid, itemName, 1, {}, 1)

		_purchases[sid] = (_purchases[sid] or 0) + 1
		char:SetData("ExamplePurchases", _purchases[sid])

		plsr.Logger:Info("Example", string.format("SID %s bought %s for $%s", sid, itemName, price), { console = true })
		cb(true)
	end)

	-- Using the item: callback gets (source, slot, itemDefinition)
	plsr.Inventory.Items:RegisterUse("sandwich", "Example", function(source, slot, itemDef)
		plsr.Inventory.Items:RemoveSlot(slot.Owner, slot.Name, 1, slot.Slot, slot.invType)
		plsr.Execute:Client(source, "Notification", "Success", "Tasty")
	end)

	plsr.Chat:RegisterCommand("purchases", function(source, args, rawCommand)
		local char = plsr.Fetch:CharacterSource(source)
		if char then
			plsr.Chat.Send.System:Single(source, string.format("Purchases: %s", EXAMPLE:GetPurchaseCount(char:GetData("SID"))))
		end
	end, {
		help = "Show how many things you've bought",
		params = {},
	}, 0)
end)

local function cleanup(source)
	_lastPurchase[source] = nil
end
AddEventHandler("Characters:Server:PlayerLoggedOut", cleanup)
AddEventHandler("Characters:Server:PlayerDropped", cleanup)
