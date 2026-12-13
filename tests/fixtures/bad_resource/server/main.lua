plsr.Logger:Info("Fixture", "top level")                             -- P010

local comp = exports["pulsar_core"]:FetchComponent("Fetch")          -- P021

CreateThread(function()
	plsr.Callbacks:RegisterServerCallback("Fixture:Pay", function(source, data, cb)
		plsr.Wallet:Modify(source, data.amount)                      -- P030
		cb(true)
	end)
	plsr.Execute:Client(1, "Phone.Notification", "Add", "x")         -- P040
	plsr.Execute:Client(1, "Notification", "NoSuchMethod", "x")      -- P041
	plsr.Inventory:AddItem(1, "also_not_an_item", 1, {}, 1)          -- P051
	MySQL.query.await("SELECT 1")                                    -- M003
end)
