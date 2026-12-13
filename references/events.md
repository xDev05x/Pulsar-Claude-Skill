# Pulsar framework events

Local events (`AddEventHandler`) unless marked **net** (needs `RegisterNetEvent` on the receiving side). Argument lists are taken from the `TriggerEvent` sites in source. The count is how many handlers exist in the framework, a rough measure of how standard the hook is.

This page covers the hooks you'll use most. For any other event name, grep `names-index.md` (every event in the framework: which side handles it, which side fires it, and whether it's a net event) before you rely on it.

## Component lifecycle (both sides)

| Event | Args | Use |
|---|---|---|
| `Proxy:Shared:RegisterReady` | none | Register your component here (129 handlers). Fires at core ready and on every resource start. |
| `Proxy:Shared:ExtendReady` | component | Extend another component (`if component == "Fetch" then ExtendComponent(...)`). |
| `Core:Shared:Ready` | none | Legacy Mythic boot hook. Don't use it in new code; use `CreateThread` + `plsr.X`. |

## Character lifecycle

**Server**

| Event | Args | Notes |
|---|---|---|
| Middleware `Characters:Spawning` | source | Per-character setup. Use `plsr.Middleware:Add`, not AddEventHandler. |
| Middleware `Characters:Creating` | source, doc | Return `{ { Key = default } }` to seed new-character data. |
| `Characters:Server:PlayerLoggedOut` | source, cData | Character went back to select screen. Clean up per-source state. |
| `Characters:Server:PlayerDropped` | source, cData | Player disconnected while in a character. Clean up too. |
| `Characters:Server:DropCleanup` | source | After drop, once stores are deleted. |
| `Characters:Server:CharacterDeleted` | ... | |
| `Player:Server:Connected` | source | Account (not character) loaded. |
| `Core:Server:ForceSave` | none | Restart incoming; flush anything you cache. |
| `Jobs:Server:JobUpdate` | source | A character's jobs changed. |
| `Job:Server:DutyAdd` | dutyData, source, stateId, callsign | Went on duty. |
| `Job:Server:DutyRemove` | dutyData, source, ... | Went off duty. |
| `Wallet:Shared:CashModified` | sid, delta | Cash changed. |
| `Vehicles:Server:Deleted` | veh, VIN | |
| `<Res>:Server:Startup` | none | Some resources fire their own startup event once their data is loaded (`Labor:`, `Businesses:`, `Finance:`, `Casino:`, `Drugs:`...). Register callbacks for features that depend on them inside it, as pulsar_businesses does. |
| `Phone:Server:RegisterCallbacks` / `Phone:Server:RegisterMiddleware` | none | Phone app integration points. |

To handle cleanup in one place, hook both `PlayerLoggedOut` and `PlayerDropped`. pulsar_tow does this for its `_activeTowers[source]`.

**Client**

| Event | Args | Notes |
|---|---|---|
| `Characters:Client:Spawn` | none | Character is in the world; start loops and create blips/zones here (86 handlers). |
| `Characters:Client:Logout` | none | Tear down everything from Spawn (100 handlers). |
| `Characters:Client:Spawned` | none | **net**, fired by the server just before `Spawn`. Prefer `Spawn`. |
| `Characters:Client:Updated` | key | A character data key changed. Read it via `plsr.State.character[key]`. |
| `Characters:Client:SetData` | key, value | **net**, the raw sync behind `char:SetData`. |
| `Job:Client:DutyChanged` | jobId or false, [oldJobId] | **net** |
| `Ped:Client:Died` | [execution] | |

Gate long-running client threads on `plsr.State.flags.loggedIn` and exit them on Logout.

## World / interaction (client)

| Event | Args |
|---|---|
| `Polyzone:Enter` | id, testedPoint, insideZones, data |
| `Polyzone:Exit` | id, testedPoint, insideZones, data |
| `Vehicles:Client:EnterVehicle` | veh, seat, class |
| `Vehicles:Client:ExitVehicle` | veh |
| `Vehicles:Client:BecameDriver` | veh, seat, class |
| `Vehicles:Client:SwitchVehicleSeat` | ... |
| `Keybinds:Client:KeyUp:<bindId>` / `Keybinds:Client:KeyDown:<bindId>` | none. Shared binds: `primary_action`, `secondary_action`, `cancel_action`. |

Polyzone events fire for **every** zone, so filter on `id` (or `data`) first thing in the handler.

Targeting, PedInteraction, ListMenu, Confirm and Input entries name an `event` that is fired as a **local client event** when chosen. Handle it with `AddEventHandler("MyRes:Client:DoThing", function(entityData, data) ... end)`. For targeting, `entityData.entity` is the target entity and the option's `data` is passed through. From there call a server callback to do anything authoritative.

## Writing your own events

- Naming: `Resource:Side:Action`, e.g. `Tow:Server:RequestTruck`, `Tow:Client:MarkPickup`.
- Server-handled net events receive a client-controlled payload. Validate as you would a callback (SKILL.md rule 5).
- `TriggerClientEvent(name, -1, ...)` broadcasts to everyone. Prefer state bags/GlobalState for state that late joiners also need.
