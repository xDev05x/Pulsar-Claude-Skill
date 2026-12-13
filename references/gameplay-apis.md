# Pulsar gameplay APIs: patterns that work

This covers the most-used calls and their shapes. **S** = server, **C** = client. Many components exist on both sides under the same name with *different* parameters (the server version usually takes `source` first). Check the side in `api-index.md`.

## Contents
- [Inventory & items](#inventory--items)
- [Money: cash & banking](#money-cash--banking)
- [Jobs & duty](#jobs--duty)
- [Chat commands](#chat-commands)
- [Targeting, polyzones, interaction peds](#targeting-polyzones-interaction-peds)
- [HUD UI: notifications, progress, menus, input, confirm](#hud-ui)
- [Keybinds, blips, sounds, animations](#keybinds-blips-sounds-animations)
- [Vehicles](#vehicles)
- [Phone notifications, reputation, loot](#phone-notifications-reputation-loot)
- [Building a NUI](#building-a-nui)

---

## Inventory & items

Owner + invType identify an inventory. For a character's pockets, **owner = SID, invType = 1**.

**S**
```lua
local sid = char:GetData("SID")
plsr.Inventory:AddItem(sid, "water", 2, {}, 1)                 -- (Owner, Name, Count, metadata, invType, ...)
plsr.Inventory.Items:Has(sid, 1, "lockpick", 1)                -- (owner, invType, item, count) -> bool
plsr.Inventory.Items:GetCount(sid, 1, "lockpick")              -- -> number
plsr.Inventory.Items:Remove(sid, 1, "lockpick", 1)             -- (owner, invType, item, count) -> bool
plsr.Inventory.Items:RemoveSlot(slot.Owner, slot.Name, 1, slot.Slot, slot.invType)   -- remove from a specific slot
plsr.Inventory.Items:GetFirst(sid, "lockpick", 1)              -- (Owner, Name, invType) -> slot
plsr.Inventory.Items:GetData("lockpick")                       -- item definition (label, price, weight...)
plsr.Inventory:UpdateMetaData(slot.id, newMeta)                -- returns merged metadata
plsr.Inventory:OpenSecondary(source, invType, owner, ...)      -- open a second inventory (stash, trunk)
plsr.Inventory.Poly:Create(data)                               -- stash/shop zones (copy an existing call)
```
Pattern: **check, then remove, then grant**, and only grant if the remove succeeded:
```lua
if plsr.Inventory.Items:Has(sid, 1, "scrap", 5) and plsr.Inventory.Items:Remove(sid, 1, "scrap", 5) then
    plsr.Inventory:AddItem(sid, "steel", 1, {}, 1)
end
```

**Use handlers (S):**
```lua
plsr.Inventory.Items:RegisterUse("bandage", "MyRes", function(source, slot, itemDef)
    -- slot: { Owner, Name, Slot, invType, id, MetaData, CreateDate, ... }; itemDef: definition table
    plsr.Callbacks:ClientCallback(source, "MyRes:UseBandage", {}, function(ok)
        if ok then plsr.Inventory.Items:RemoveSlot(slot.Owner, slot.Name, 1, slot.Slot, slot.invType) end
    end)
end)
```
The second argument is a unique handler id (normally your resource/component name). Registering marks the item usable. If the definition has `animConfig`, the inventory plays it first and only calls you if it completed. Items with `durability` stop being usable once expired.

**C:** `plsr.Inventory.Check.Player:HasItem(item, count)`, `:HasItems(items)`, `plsr.Inventory.Items:Has(item, count)`, `plsr.Inventory.Items:GetCount(item)`. Use these for UI gating only and re-check on the server.

**Item definitions** live in `pulsar_inventory/items/<category>.lua` (shared script). Copy a neighbour:
```lua
_itemsSource["mycategory"] = {
    {
        name = "my_item", label = "My Item", description = "...",
        price = 100, type = 1, rarity = 1, weight = 0.5,
        isStackable = 10,          -- false or max stack
        isUsable = true, isRemoved = true, isDestroyed = true, closeUi = true,
        metalic = false, durability = 60 * 60 * 24 * 7,   -- seconds, optional
        -- optional: animConfig, statusChange, staticMetadata, useRestrict = { job = { id = "police", duty = true } }
    },
}
```
New categories need a new file (picked up by `items/**/*.lua`). The icon goes in `pulsar_inventory/ui/images/items/<name>.webp`. Items can also come from the `custom_items` DB table.

## Money: cash & banking

**S**
```lua
plsr.Wallet:Get(source)                       -- cash number
plsr.Wallet:Has(source, amount)               -- bool
plsr.Wallet:Modify(source, -250)              -- negative = take; returns new balance, or false if it would go below 0
plsr.Wallet:Modify(source, 250, true)         -- 3rd arg skipNotify

local acct = plsr.Banking.Accounts:GetPersonal(char:GetData("SID"))   -- { Account, Balance, Type, Owner, Name }
local org  = plsr.Banking.Accounts:GetOrganization("police")          -- job/org account
plsr.Banking.Balance:Has(acct.Account, amount)
plsr.Banking.Balance:Charge(acct.Account, amount, { type = "bill", title = "...", description = "..." })  -- checks Has first; positive amount
plsr.Banking.Balance:Deposit(acct.Account, amount, { type = "deposit", title = "...", description = "...", data = {} }, skipPhoneNoti)
plsr.Banking.Balance:Withdraw(acct.Account, amount, txLog)
```
Always use the result: `if plsr.Wallet:Modify(source, -price) then <give goods> end`. Amounts are floored to integers, and `Charge`/`Deposit` expect positive amounts.

## Jobs & duty

**S**
```lua
plsr.Jobs.Permissions:HasJob(source, "police")                                   -- any grade
plsr.Jobs.Permissions:HasJob(source, "police", workplaceId, gradeId, gradeLevel, checkDuty, permissionKey)
plsr.Jobs.Permissions:HasPermissionInJob(source, "police", "PD_HIGH_COMMAND")
plsr.State:Player(source).onDuty == "police"                                      -- quick duty check
plsr.Jobs.Duty:On(source, "tow", hideNotify) / :Off(source, "tow") / :Get(source, "tow")
plsr.Jobs.Duty:GetDutyData("tow")                                                 -- { Count, ... } or nil
plsr.Jobs:GiveJob(stateId, jobId, workplaceId, gradeId) / :RemoveJob(stateId, jobId)
```
**C:** `plsr.Jobs.Permissions:HasJob(jobId, ...)` (no source), `plsr.State.flags.onDuty`.

## Chat commands

**S** (`pulsar_chat/server/commands.lua`):
```lua
plsr.Chat:RegisterCommand("dothing", function(source, args, rawCommand)
    plsr.Chat.Send.System:Single(source, "done")
end, {
    help = "Does the thing",
    params = { { name = "Target", help = "State ID" } },
}, 1,                                   -- exact arg count, or -1 for any
{ { Id = "police" }, { Id = "ems" } })  -- optional: on-duty job restriction (Id, Workplace, Grade, Level)

plsr.Chat:RegisterAdminCommand("name", cb, suggestion, argCount)
plsr.Chat:RegisterStaffCommand("name", cb, suggestion, argCount)
```
Replies: `plsr.Chat.Send.System:Single(source, msg)`, `plsr.Chat.Send.Server:Single(source, msg)`. Register commands inside a `CreateThread` at startup.

## Targeting, polyzones, interaction peds

All **C**. Menu option tables share one shape across Targeting, PedInteraction and Zones:
```lua
{
    icon = "truck-pickup",              -- Font Awesome name
    text = "Request Tow Truck",          -- or textFunc = function(data, entityData) return "..." end
    event = "MyRes:Client:Request",      -- local client event: AddEventHandler(event, function(entityData, data) ... end)
    data = { anything = true },
    minDist = 2.0,
    jobPerms = { { job = "tow", reqDuty = true } },     -- also workplace, grade, reqOffDuty, permissionKey
    item = "lockpick",                   -- requires item
    rep = { id = "Mining", level = 2 },
    state = "SOME_STATE",                -- character States entry
    tempjob = "Fishing",
    isEnabled = function(data, entityData) return true end,
}
```
```lua
plsr.Targeting.Zones:AddBox(zoneId, icon, center, length, width, { heading = h, minZ = z1, maxZ = z2 }, menu, proximity, enabled)
plsr.Targeting.Zones:AddPoly(...) / :AddCircle(...) / :RemoveZone(zoneId)
plsr.Targeting.Zones:Refresh()               -- rebuilds the zone set; call it after adding or removing zones at runtime
plsr.Targeting:AddObject(modelHash, icon, menu, proximity) / :AddEntity(entity, icon, menu, proximity)
plsr.Targeting:AddPed(entity, ...) / :AddVehicleOption(optionId, option) / :AddPlayerOption(optionId, option)

plsr.PedInteraction:Add(id, model, vector3(x, y, z), heading, range, menu, icon, scenario)
plsr.PedInteraction:Remove(id)

plsr.Polyzone.Create:Box(id, center, length, width, { heading = h, minZ = z1, maxZ = z2 }, data)
plsr.Polyzone.Create:Circle(id, center, radius, options, data) / :Poly(id, points, options, data)
plsr.Polyzone:Remove(id)
plsr.Polyzone:IsCoordsInZone(coords, id)
-- then: AddEventHandler("Polyzone:Enter", function(id, point, inside, data) if id ~= "myzone" then return end ... end)
```
Create zones, peds and blips on `Characters:Client:Spawn` or at start, and remove them on `Characters:Client:Logout` if they're character-specific.

## HUD UI

All **C** (pulsar_hud).
```lua
plsr.Notification:Success("msg", 5000, "icon") / :Warn / :Error / :Info / :Standard   -- (message, duration, icon)
plsr.Notification.Persistent:Info("myid", "msg", "icon"); plsr.Notification.Persistent:Remove("myid")

plsr.Progress:Progress({
    name = "myres_action", duration = 5000, label = "Doing thing", canCancel = true,
    useWhileDead = false, ignoreModifier = false, disarm = true,
    controlDisables = { disableMovement = true, disableCarMovement = true, disableMouse = false, disableCombat = true },
    animation = { animDict = "...", anim = "...", flags = 49 },   -- or { task = "WORLD_HUMAN_..." }
    prop = { model = "...", bone = 57005, coords = { x=0, y=0, z=0 }, rotation = { x=0, y=0, z=0 } },
}, function(wasCancelled)
    if not wasCancelled then plsr.Callbacks:ServerCallback("MyRes:Finish", {}) end
end)
-- variants: ProgressWithStartEvent(action, start, finish), ProgressWithTickEvent(action, tick, finish),
--           ProgressWithStartAndTick(action, start, tick, finish); plsr.Progress:Cancel()

plsr.ListMenu:Show({
    main = { label = "Shop", items = {
        { label = "Buy Water", description = "$5", event = "MyRes:Client:Buy", data = { item = "water" } },
        { label = "More", submenu = "more" },
        { label = "Nope", disabled = true },
    } },
    more = { label = "More", items = { ... } },
})   -- event fires as TriggerEvent(event, data)

plsr.Input:Show("Title", "Label", {
    { id = "amount", type = "number", options = { inputProps = { min = 1, max = 100 } } },
}, "MyRes:Client:Submitted", { extra = 1 })
AddEventHandler("MyRes:Client:Submitted", function(values, data) -- values.amount
end)

plsr.Confirm:Show("Remove Board", { yes = "MyRes:Client:Yes", no = "MyRes:Client:No" }, "Are you sure?", { id = 5 }, "Cancel", "Remove")

plsr.Action:Show("myres_hint", "{keybind}primary_action{/keybind} Open", duration) ; plsr.Action:Hide("myres_hint")
plsr.Interaction:RegisterMenu(id, label, icon, action, shouldShow, labelFunc)    -- radial interaction menu entry
plsr.Menu:Create(id, label, openCb, closeCb)  -- full NUI menu builder (Button, Slider, CheckBox, Select, Input...)
```
From the server, show a notification with `plsr.Execute:Client(source, "Notification", "Success", msg, duration, icon)`.

## Keybinds, blips, sounds, animations

```lua
-- C
plsr.Keybinds:Add("myres_toggle", "F7", "keyboard", "MyRes - Toggle Thing", function() ... end, function() ... end)
-- (id, defaultKey, "keyboard"|"pad", description, keydownCb, keyupCb, global). Player-rebindable via FiveM keybinds.
-- shared binds instead: AddEventHandler("Keybinds:Client:KeyUp:primary_action", ...)

plsr.Blips:Add("myres_shop", "Shop", coords, 52, 2, 0.8)   -- (id, name, coords, sprite, colour, scale, display, category, flashes)
plsr.Blips:Remove("myres_shop")

plsr.Animations.Emotes:Play("mechanic", false, 5000, true)  -- (emote, fromUserInput, time, notCancellable, skipDisarm)
plsr.Animations.Emotes:ForceCancel()
plsr.Sounds.Play:Distance(5.0, "sound_name", 0.2)          -- check the index for the other Play variants
plsr.UISounds.Play:FrontEnd(-1, "SELECT", "HUD_FRONTEND_DEFAULT_SOUNDSET")
```

## Vehicles

**S**
```lua
plsr.Vehicles:SpawnTemp(source, model, class, coords, heading, function(veh, VIN, plate) ... end, { Make=, Model=, Value= })
plsr.Vehicles.Keys:Add(source, VIN) / :Has(source, VIN) / :Remove(source, VIN)   -- not :Give
plsr.Vehicles:Delete(veh, function(success) end)
plsr.State.Entity(veh).VIN                       -- vehicle identity lives in entity state
```
`pulsar_tow/server/server.lua` is a compact end-to-end example: job, duty, temp vehicle, keys, cleanup.

## Phone notifications, reputation, loot

```lua
-- S
plsr.Phone.Notification:Add(source, "Title", "Body", os.time(), 6000, "app_id", {}, {})   -- time in seconds (see pulsar_tow)
plsr.Reputation:GetLevel(source, "Mining") ; plsr.Reputation:HasLevel(source, "Mining", 3)
plsr.Loot:CustomWeightedSetWithCount(set, sid, 1)    -- weighted loot into an inventory (copy an existing call for `set`)
-- C
plsr.Reputation:GetLevel("Mining")
```

## Building a NUI

The framework's UIs (taxi, hud, admin, games) are **Svelte 5 + Vite + TypeScript** in `ui/`, built to `ui/dist`:
```lua
-- fxmanifest.lua
ui_page 'ui/dist/index.html'
files { 'ui/dist/index.html', 'ui/dist/assets/*' }
```
- Lua → UI: `SendNUIMessage({ type = "MYRES_SHOW", data = {...} })`. The UI listens for `message` events and switches on `type`.
- UI → Lua: `fetch(\`https://${GetParentResourceName()}/MyRes:Close\`, { method: "POST", body: JSON.stringify(data) })` paired with `RegisterNUICallback("MyRes:Close", function(data, cb) SetNuiFocus(false, false) cb("ok") end)`. Always call `cb`.
- Focus: `SetNuiFocus(true, true)` when opening, and release it on every close path, including the Escape key.
- Vite `base: './'` so asset URLs resolve under `nui://`. Build with `npm run build` / `bun run build` before deploying, and commit or ship `dist`.
- Anything the UI sends is client input; route actions through server callbacks.
