local QBCore = exports['qb-core']:GetCoreObject()                   -- P020

CreateThread(function()
	plsr.Notification.Error("dot instead of colon")                 -- P004
	plsr.Fetch:CharacterSource(1)                                    -- P003 (server only)
	plsr.Nonexistent:DoThing()                                       -- P001
	plsr.Notification:Warning("no such method")                      -- P002
	plsr.Callbacks:ServerCallback("Fixture:NoSuchCallback", {}, function() end)   -- P050
	plsr.Inventory.Items:Has("not_a_real_item", 1)                   -- P051
	TriggerServerEvent("Characters:Server:Spawninng")                -- P053
end)

AddEventHandler("Characters:Client:Spwn", function() end)            -- P052

for i = 1, 3 do
	i = i + 1                                                        -- L001
end

local opts = { global = true }                                       -- L002
