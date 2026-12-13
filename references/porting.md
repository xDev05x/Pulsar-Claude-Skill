# Porting QBCore / Qbox / ESX / ox scripts to Pulsar

## Procedure

1. **Inventory the touchpoints** before editing anything:
   ```bash
   grep -rnE "QBCore|ESX|qbx|exports\[|exports\.|lib\.(callback|notify|progress|registerContext|showContext|inputDialog|alertDialog|addCommand|points|zones)|TriggerServerEvent|RegisterNetEvent|RegisterServerEvent|MySQL\." <script>
   ```
   Put them in a list grouped by concern (player/identity, money, items, jobs, callbacks, notify/UI, target, zones, DB).
2. **Look for a bridge layer.** Many commercial scripts isolate the framework in `bridge/`, `framework/`, `modules/fw/<name>/`, `server/editable*.lua`, or a `Config.Framework` switch. If one exists, **add a `pulsar` implementation of that interface** (copy the qb-core one, swap each function body using the tables below, and add `pulsar` to the framework detection) instead of rewriting the script's logic. It's a smaller diff and survives script updates.
3. **Map each touchpoint** using the tables below. For every mapped call, confirm the Pulsar side in `api-index.md` (name, side, argument order).
4. **Fix the manifest**: add the Pulsar header (SKILL.md rule 1), and remove `@qb-core/...`, `@es_extended/imports.lua` and similar. Keep `@ox_lib/init.lua` only if you still use ox_lib *utility* features (Pulsar ships ox_lib in `[standalone]`); framework features should go through `plsr`.
5. **Harden while you're in there.** Ported scripts often trust client events (`TriggerServerEvent("x:pay", amount)`). Move the amount/item lookup server-side.
6. Run `scripts/pulsar_check.py` on the result, then list what needs in-game testing.

## Identity & player object

| QBCore / Qbox | ESX | Pulsar (server) |
|---|---|---|
| `QBCore.Functions.GetPlayer(src)` / `exports.qbx_core:GetPlayer(src)` | `ESX.GetPlayerFromId(src)` | `local char = plsr.Fetch:CharacterSource(src)` (nil if no character loaded) |
| `QBCore.Functions.GetPlayerByCitizenId(cid)` | `ESX.GetPlayerFromIdentifier(id)` | `plsr.Fetch:SID(stateId)` |
| `QBCore.Functions.GetPlayers()` / `GetQBPlayers()` | `ESX.GetExtendedPlayers()` | `plsr.Fetch:AllCharacters()` (keyed by source) |
| `Player.PlayerData.citizenid` | `xPlayer.identifier` | `char:GetData("SID")`, the stable per-character key |
| `Player.PlayerData.source` | `xPlayer.source` | `char:GetData("Source")` |
| `Player.PlayerData.charinfo.firstname/lastname` | `xPlayer.getName()` | `char:GetData("First")`, `char:GetData("Last")` |
| `charinfo.phone` | — | `char:GetData("Phone")` |
| `charinfo.gender` | `xPlayer.get("sex")` | `char:GetData("Gender")` |
| `PlayerData.metadata[k]` / `Player.Functions.SetMetaData(k, v)` | `xPlayer.get/set` | `char:GetData(k)` / `char:SetData(k, v)`. Seed defaults with `Characters:Creating` middleware. |
| `PlayerData.license` | `xPlayer.identifier` (license) | account: `plsr.Fetch:Source(src):GetData("Identifier")` |
| `QBCore.Functions.HasPermission(src, "admin")` | `xPlayer.getGroup()` | `plsr.Fetch:Source(src).Permissions:IsAdmin()` / `:IsStaff()` / `:GetLevel()` |
| client `QBCore.Functions.GetPlayerData()` | `ESX.GetPlayerData()` | `plsr.State.character.<Key>` (read-only mirror) |
| `QBCore:Client:OnPlayerLoaded` / `esx:playerLoaded` | | client `Characters:Client:Spawn`. Server: `plsr.Middleware:Add("Characters:Spawning", fn)` |
| `QBCore:Client:OnPlayerUnload` / `esx:onPlayerLogout` | | client `Characters:Client:Logout`. Server: `Characters:Server:PlayerLoggedOut` + `Characters:Server:PlayerDropped` |
| `LocalPlayer.state.isLoggedIn` | | `plsr.State.flags.loggedIn` |
| `PlayerData.metadata.isdead` / `inlaststand` | | `plsr.State.flags.isDead` (C) / `plsr.State:Player(src).isDead` (S) |
| `PlayerData.metadata.ishandcuffed` | | `plsr.State.flags.isCuffed` / `plsr.State:Player(src).isCuffed` |

## Money

| QBCore | ESX | Pulsar (server) |
|---|---|---|
| `Player.Functions.AddMoney("cash", n)` | `xPlayer.addMoney(n)` | `plsr.Wallet:Modify(src, n)` |
| `Player.Functions.RemoveMoney("cash", n)` | `xPlayer.removeMoney(n)` | `if plsr.Wallet:Modify(src, -n) then ... end` (false if insufficient) |
| `Player.PlayerData.money.cash` | `xPlayer.getMoney()` | `plsr.Wallet:Get(src)` / `plsr.Wallet:Has(src, n)` |
| `AddMoney("bank", n, reason)` | `xPlayer.addAccountMoney("bank", n)` | `local a = plsr.Banking.Accounts:GetPersonal(char:GetData("SID"))` then `plsr.Banking.Balance:Deposit(a.Account, n, { type = "deposit", title = "...", description = reason })` |
| `RemoveMoney("bank", n)` | `removeAccountMoney("bank", n)` | `plsr.Banking.Balance:Charge(a.Account, n, { type = "bill", title = "...", description = "..." })` (checks balance; positive n) |
| `money.bank` | `getAccount("bank").money` | `a.Balance` or `plsr.Banking.Balance:Get(a.Account)` |
| society/`qb-management` `AddMoney(job, n)` | `esx_addonaccount` society | `plsr.Banking.Balance:Deposit(plsr.Banking.Accounts:GetOrganization(jobId).Account, n, txLog)` |
| `"crypto"` | | `plsr.Crypto` (see index) |

## Items

Owner is the SID; invType `1` is the character's pocket inventory.

| QBCore / ox_inventory | Pulsar (server) |
|---|---|
| `Player.Functions.AddItem(name, n, slot, info)` / `exports.ox_inventory:AddItem(src, name, n, meta)` | `plsr.Inventory:AddItem(sid, name, n, meta or {}, 1)` |
| `Player.Functions.RemoveItem(name, n)` / `ox:RemoveItem(src, name, n)` | `plsr.Inventory.Items:Remove(sid, 1, name, n)` |
| remove from the used slot | `plsr.Inventory.Items:RemoveSlot(slot.Owner, slot.Name, 1, slot.Slot, slot.invType)` |
| `Player.Functions.GetItemByName(name)` / `ox:GetItem(src, name)` | `plsr.Inventory.Items:GetFirst(sid, name, 1)` |
| `HasItem(src, name, n)` / `ox:Search(src, "count", name)` | `plsr.Inventory.Items:Has(sid, 1, name, n)` / `:GetCount(sid, 1, name)` |
| `QBCore.Shared.Items[name]` | `plsr.Inventory.Items:GetData(name)` |
| `QBCore.Functions.CreateUseableItem(name, function(src, item))` / ox `exports(name, ...)` item callbacks | `plsr.Inventory.Items:RegisterUse(name, "MyRes", function(src, slot, itemDef) end)` |
| `item.info` / `item.metadata` | `slot.MetaData`; update with `plsr.Inventory:UpdateMetaData(slot.id, meta)` |
| `TriggerClientEvent("inventory:client:ItemBox", ...)` | not needed, the inventory shows add/remove alerts |
| stash `exports.ox_inventory:RegisterStash` + `openInventory` | `plsr.Inventory.Poly:Create(...)` / `plsr.Inventory:OpenSecondary(...)` / `plsr.Inventory.Stash:Open(...)`. Copy an existing pulsar_jail or pulsar_businesses stash. |
| client `QBCore.Functions.HasItem(name)` / `ox:Search` | `plsr.Inventory.Check.Player:HasItem(name, n)` (UI gating only) |
| item defs in `qb-core/shared/items.lua` / `ox_inventory/data/items.lua` | `pulsar_inventory/items/<category>.lua` (see gameplay-apis.md) + image `ui/images/items/<name>.webp` |

## Jobs

| QBCore / ESX | Pulsar |
|---|---|
| `Player.PlayerData.job.name == "police"` | S: `plsr.Jobs.Permissions:HasJob(src, "police")`. C: `plsr.Jobs.Permissions:HasJob("police")` |
| `job.onduty` | S: `plsr.State:Player(src).onDuty == "police"`. C: `plsr.State.flags.onDuty == "police"` |
| `job.grade.level >= 3` | `plsr.Jobs.Permissions:HasJob(src, "police", false, false, 3)` |
| `job.isboss` | `plsr.Jobs.Permissions:HasPermissionInJob(src, jobId, "<permission key>")` or `IsOwner` (check the job's grade permission keys) |
| `Player.Functions.SetJob(job, grade)` | `plsr.Jobs:GiveJob(sid, jobId, workplaceId, gradeId)` |
| `SetJobDuty(bool)` / `QBCore:ToggleDuty` | `plsr.Jobs.Duty:On(src, jobId)` / `:Off(src, jobId)` |
| `QBCore:Client:OnJobUpdate` / `esx:setJob` | S: `Jobs:Server:JobUpdate`. C: `Job:Client:DutyChanged` |
| count cops online | `(plsr.Jobs.Duty:GetDutyData("police") or {}).Count or 0` |

Players can hold several jobs at once, so ask "has job X", not "what is the job".

## Callbacks, events, notifications

| QBCore / ESX / ox_lib | Pulsar |
|---|---|
| `QBCore.Functions.CreateCallback(name, function(src, cb, ...))` / `ESX.RegisterServerCallback` / `lib.callback.register(name, function(src, ...) return x end)` | `plsr.Callbacks:RegisterServerCallback(name, function(src, data, cb) cb(x) end)`. **One `data` arg**: pack multiple args into a table. ox_lib `return x` becomes `cb(x)`. |
| `QBCore.Functions.TriggerCallback(name, cb, ...)` / `lib.callback(name, false, cb, ...)` | `plsr.Callbacks:ServerCallback(name, { ... }, cb)` |
| `lib.callback.await(name, false, ...)` | promise + `Citizen.Await` around `ServerCallback` (core-concepts.md) |
| `lib.callback.register` on the client / server → client await | `plsr.Callbacks:RegisterClientCallback(name, function(data, cb))` + `plsr.Callbacks:ClientCallback(src, name, data, cb)` |
| `QBCore.Functions.Notify(msg, "error")` / `lib.notify({type="error"})` / `ESX.ShowNotification` | C: `plsr.Notification:Error(msg)` (`Success`, `Info`, `Warn`) |
| `TriggerClientEvent("QBCore:Notify", src, msg, "success")` / `lib.notify` from the server | `plsr.Execute:Client(src, "Notification", "Success", msg)` |
| `QBCore.Commands.Add(name, help, args, argsRequired, fn, "admin")` / `lib.addCommand` / `RegisterCommand` | `plsr.Chat:RegisterCommand(name, fn(src, args, raw), { help = , params = { { name = , help = } } }, argCount)`. Admin: `plsr.Chat:RegisterAdminCommand`. Staff: `RegisterStaffCommand`. |
| `print`/`QBCore.Debug` / discord logs | `plsr.Logger:Info("MyRes", msg, { console = true, file = true, discord = {...} })` |

## UI & world

| QBCore / ox | Pulsar (client) |
|---|---|
| `QBCore.Functions.Progressbar(name, label, ms, ..., anim, prop, ..., onFinish, onCancel)` / `lib.progressBar({...})` | `plsr.Progress:Progress({ name, duration, label, canCancel, controlDisables = {...}, animation = {...}, prop = {...} }, function(cancelled) end)`. `lib.progressBar` returns bool synchronously; wrap in a promise if you need that. |
| `exports["qb-menu"]:openMenu` / `lib.registerContext + showContext` | `plsr.ListMenu:Show({ main = { label, items = { { label, description, event, data, submenu } } } })` |
| `exports["qb-input"]:ShowInput` / `lib.inputDialog` | `plsr.Input:Show(title, label, inputs, event, data)` + `AddEventHandler(event, function(values, data))` (async, event-based) |
| `lib.alertDialog` | `plsr.Confirm:Show(title, { yes = ev, no = ev }, description, data, denyLabel, acceptLabel)` |
| `exports["qb-core"]:DrawText` / `lib.showTextUI` | `plsr.Action:Show(id, "{keybind}primary_action{/keybind} Open")` / `plsr.Action:Hide(id)` |
| `exports["qb-target"]:AddBoxZone` / `exports.ox_target:addBoxZone` | `plsr.Targeting.Zones:AddBox(id, icon, center, length, width, { heading, minZ, maxZ }, menu, proximity)` + `plsr.Targeting.Zones:Refresh()` at runtime. Option keys: `icon, text, event, data, jobPerms, item, isEnabled, minDist`. ox `onSelect = fn` becomes an `event` name plus an `AddEventHandler`. |
| `ox_target:addModel` / `qb-target AddTargetModel` | `plsr.Targeting:AddObject(modelHash, icon, menu, proximity)` |
| `ox_target:addLocalEntity` / `AddTargetEntity` | `plsr.Targeting:AddEntity(entity, icon, menu, proximity)` |
| `addGlobalVehicle` / `addGlobalPlayer` | `plsr.Targeting:AddVehicleOption(id, option)` / `:AddPlayerOption(id, option)` |
| spawned shop/NPC peds with target | `plsr.PedInteraction:Add(id, model, vector3, heading, range, menu, icon, scenario)` |
| `PolyZone` BoxZone:Create + onPlayerInOut / `lib.zones.box` | `plsr.Polyzone.Create:Box(id, center, length, width, opts, data)` + `Polyzone:Enter` / `Polyzone:Exit` events (filter by id) |
| `lib.points` | Polyzone circle zone, or a distance thread gated on `loggedIn` |
| `RegisterKeyMapping` + `RegisterCommand("+x")` | `plsr.Keybinds:Add(id, key, "keyboard", desc, downCb, upCb)` |
| `AddBlipForCoord` boilerplate | `plsr.Blips:Add(id, name, coords, sprite, colour, scale)` |
| `QBCore.Functions.SpawnVehicle` + `vehiclekeys:client:SetOwner` | S: `plsr.Vehicles:SpawnTemp(src, model, class, coords, heading, cb, info)` + `plsr.Vehicles.Keys:Add(src, VIN)` |
| `exports["qb-phone"]`/`lb-phone` notifications | S: `plsr.Phone.Notification:Add(src, title, body, os.time(), duration, app, actions, data)` |
| dispatch (`ps-dispatch`, `cd_dispatch`) | `plsr.EmergencyAlerts` (pulsar_mdt) or `plsr.Robbery:TriggerPDAlert`. Check the index and copy a robbery alert call. |

## Database

QBCore/ESX schemas (`players.citizenid`, `users.identifier`, `player_vehicles`) don't exist in Pulsar. Key your own tables by **SID**, create them with `CREATE TABLE IF NOT EXISTS` at resource start, and use oxmysql (`MySQL.*.await`, same API as most scripts already use) or `plsr.Database`. Pulsar characters live in `characters` (`sid`, JSON `data`), and bank accounts in `bank_accounts`.

## Things that don't map 1:1

- **Multiple jobs per character.** There is no single `job` field.
- **Async UI.** Pulsar's Input/Confirm/ListMenu answer via events, not return values. Restructure sequential `local x = lib.inputDialog(...)` code into event handlers, or wrap it in a promise that the handler resolves.
- **Callback arity.** Pulsar callbacks carry one `data` table both ways (the reply can be multiple values).
- **Metadata.** QBCore's `metadata` bag becomes individual character keys via `GetData`/`SetData`. Don't overwrite framework keys (`Jobs`, `Cash`, `States`...).
- **Item `info` vs `MetaData`.** Item metadata generation can add fields. Merge rather than replace.
