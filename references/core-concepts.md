# Pulsar core concepts

Everything here is from `pulsar_core` and `pulsar_characters` source. Paths are relative to `resources/[pulsar]/`.

## Contents
- [The plsr proxy](#the-plsr-proxy)
- [Registering your own component](#registering-your-own-component)
- [Extending another component](#extending-another-component)
- [Callbacks](#callbacks)
- [Execute (server → client UI)](#execute-server--client-ui)
- [Middleware](#middleware)
- [Players and characters](#players-and-characters)
- [State: flags, character mirror, entity state](#state-flags-character-mirror-entity-state)
- [Database](#database)
- [Logger](#logger)
- [Config files](#config-files)
- [Resource layout](#resource-layout)

---

## The plsr proxy

`pulsar_core/core/sh_pulsar.lua` is loaded into **your** resource by `shared_script '@pulsar_core/core/sh_pulsar.lua'`. It defines a read-only global `plsr` whose `__index`:

1. returns the cached component if present;
2. otherwise polls `exports.pulsar_core:HasComponent(name)` every 50 ms for up to 5 s (this uses `Wait`, so it must run inside a thread or handler);
3. fetches it once with `FetchComponent`, caches it, and returns it. If it never appears, it raises `plsr.X never became available (5s timeout) — is its resource started?`.

The cache entry is dropped on `Proxy:Shared:ExtendReady` for that component, which fires whenever it is (re)registered, so restarting a dependency self-heals. That's why you should keep accessing `plsr.X` at call time instead of saving it in a top-level local.

The component crosses an export boundary, so you get a marshalled copy: functions become remote calls and metatables are stripped. `sh_pulsar.lua` rebuilds the sugar for `State` locally (see below). Don't rely on metatable behaviour or identity of other components' tables.

`plsr` is read-only (`plsr.X = ...` raises an error). Assigning deeper (`plsr.Inventory.Donator = {...}`) only mutates your resource's local copy. pulsar_inventory does that to add helpers for its own use, and nothing outside sees them.

Inside pulsar_core itself, code uses the raw `COMPONENTS` table. Don't use `COMPONENTS` anywhere else.

## Registering your own component

Pattern used by ~120 components (pulsar_tow, pulsar_jail, pulsar_status...):

```lua
-- server/component.lua
MYRES = {
    GetThing = function(self, stateId)
        return _things[stateId]
    end,
    Sub = {                                  -- nested namespaces are fine: plsr.MyRes.Sub:Do()
        Do = function(self, source, value) ... end,
    },
}

AddEventHandler("Proxy:Shared:RegisterReady", function()
    exports["pulsar_core"]:RegisterComponent("MyRes", MYRES)
end)
```

- `Proxy:Shared:RegisterReady` fires once core is up and again whenever any resource starts, so registration survives restarts.
- The same name can be registered separately on client and server (most do: `Tow`, `Jail`, `Inventory`).
- Keys starting with `_` (`_required`, `_name`, `_protected`) are metadata. `_protected = true` blocks overrides and extensions. `_required = {"Send"}` makes later overrides keep those keys.
- Re-registering an existing name replaces it (logged as "Overriding Existing Component").
- Do the rest of your startup in a `CreateThread` (pulsar_jail's `server/component.lua` calls `RegisterCommands()`, `RegisterCallbacks()` and `RegisterMiddleware()` from one).

## Extending another component

To add methods to a component owned by another resource (pulsar_characters adds `CharacterSource` etc. to core's `Fetch`; pulsar_vehicles adds `Keys` to `Vehicles`):

```lua
local FETCH_EXT = {
    CharacterSource = function(self, source) return ONLINE_CHARACTERS[source] end,
}

AddEventHandler("Proxy:Shared:ExtendReady", function(component)
    if component == "Fetch" then
        exports["pulsar_core"]:ExtendComponent(component, FETCH_EXT)
    end
end)
```

`ExtendReady` fires each time that component is (re)registered, so the extension is reapplied after the owner restarts. Protected components refuse extension.

## Callbacks

`pulsar_core/core/{sv,cl}_callback.lua`. Callbacks are keyed **by name only**, so prefix them with your resource (`"Tow:RequestJob"`).

Server side:
```lua
plsr.Callbacks:RegisterServerCallback("MyRes:Buy", function(source, data, cb)
    local char = plsr.Fetch:CharacterSource(source)
    if not char then return cb(false) end
    local item = Config.Shop[data and data.item]           -- look up, never trust data.price
    if not item then return cb(false) end
    if not plsr.Wallet:Modify(source, -item.price) then return cb(false) end
    plsr.Inventory:AddItem(char:GetData("SID"), data.item, 1, {}, 1)
    cb(true)
end)
```
Client side:
```lua
plsr.Callbacks:ServerCallback("MyRes:Buy", { item = "water" }, function(ok)
    if ok then plsr.Notification:Success("Purchased") end
end)
```

- `cb(...)` can pass several values. Call it exactly once on every code path; a missing `cb` leaves the client callback pending forever.
- `data` defaults to `{}` and is client-controlled.
- One pending callback per name per client: firing the same name twice before the reply overwrites the first handler. Pass the optional `extraId` (4th arg client side) to run parallel calls.
- To make it synchronous on the client, wrap it in a promise:
  ```lua
  local p = promise.new()
  plsr.Callbacks:ServerCallback("MyRes:Get", {}, function(r) p:resolve(r) end)
  local result = Citizen.Await(p)
  ```
- Server → client with a reply: `plsr.Callbacks:ClientCallback(source, "MyRes:PlaceTable", data, function(ok) ... end)` paired with `plsr.Callbacks:RegisterClientCallback("MyRes:PlaceTable", function(data, cb) ... cb(true) end)` on the client.
- Transport is latent events (50 KB/s), so large payloads are fine but slow.

Raw `RegisterNetEvent`/`TriggerServerEvent` is also used across the framework for fire-and-forget actions. Apply the same validation.

## Execute (server → client UI)

```lua
plsr.Execute:Client(source, "Notification", "Error", "Not enough cash", 5000, "money-bill")
```
This triggers `Execute:Client:Component` on the client, which calls `COMPONENTS[component][method](...)`. The limits:
- Only **top-level** component + method: `"Notification", "Error"` works, `"Phone.Notification", "Add"` does not.
- The method name is exact (`"Success"`, not `"success"`).
- Note the receiver: the method is invoked with itself as `self`, not the component, so only use it for methods that don't use `self` (Notification and similar UI calls).
- Calls are logged server-side except for Logger, Notification, Animations and Phone.

Notification methods (client): `Success`, `Warn`, `Error`, `Info`, `Standard` `(message, duration, icon)`, `Custom(message, duration, icon, style)`, `Persistent.*(id, message, icon)`, `Persistent:Remove(id)`, `Clear()`. Icons are Font Awesome names without the `fa-` prefix.

## Middleware

Ordered hook lists (`pulsar_core/sv_middleware.lua`, server only):
```lua
plsr.Middleware:Add("Characters:Spawning", function(source)
    -- runs for every character that spawns; prio lower = earlier (default 1)
end, 3)
```
Hooks used in the framework:

| Event | Args | Return | Purpose |
|---|---|---|---|
| `Characters:Spawning` | source | none | per-character load (most used, 44 hooks) |
| `Characters:Creating` | source, charDoc | `{ { Key = default } }` (list of tables merged into the new character) | seed new-character data |
| `Characters:Created` | source, doc | none | after creation |
| `Characters:GetSpawnPoints` | source, data, char | list of spawn entries | add spawn options |
| `Characters:Logout` | source | none | character logs out to select screen |
| `Characters:CharacterSelected` / `Characters:ForceStore` | source | none | |
| `playerDropped` | source, reason | none | player left |
| `Phone:Spawning`, `Phone:UIReset`, `Phone:CreateProfiles`, `Laptop:UIReset` | | | phone/laptop integration |

`TriggerEventWithData` collects returned lists. Register middleware once at resource start from a `CreateThread`, as pulsar_jail (`server/component.lua` → `RegisterMiddleware()`) and pulsar_chat do. The restart behaviour depends on which middleware file core loads: pulsar_core's manifest loads `core/sv_middleware.lua`, which clears the whole middleware table when any resource starts after boot, while the unused root `sv_middleware.lua` removes only the restarting resource's hooks. If hooks stop firing after a live restart (`ensure`), check that before debugging your own code. A full server restart is the reliable test.

## Players and characters

Two layers:

- **Player** (account): `plsr.Fetch:Source(source)` → DataStore with `GetData("AccountID" | "Name" | "Groups" | "Identifier" | "Discord")` and `player.Permissions:IsStaff()`, `:IsAdmin()`, `:GetLevel()`.
- **Character**: `plsr.Fetch:CharacterSource(source)` → nil if not loaded into a character. Also `plsr.Fetch:SID(stateId)`, `plsr.Fetch:ID(charId)`, `plsr.Fetch:CharacterData(key, value)`, `plsr.Fetch:AllCharacters()` (table keyed by source), `plsr.Fetch:GetOfflineData(stateId, key)` (DB lookup for offline characters, blocking).

Character keys, by usage count: `SID` (State ID, the stable key for everything), `First`, `Last`, `Source`, `ID` (DB id), `States` (list of string flags, e.g. `"PHONE"`), `Phone`, `Profiles`, `TempJob`, `Callsign`, `Ped`, `BankAccount`, `CryptoWallet`, `Jobs`, `Cash`, `Gender`, `Apartment`, `Licenses`, `Jailed`, `Reputations`, `Status`, `Damage`.

`char:SetData(key, value)` updates the server store and pushes `Characters:Client:SetData` to that client, except for `HP` and `Armor`. pulsar_characters persists the **whole** character table (custom keys included) into the JSON `data` column of `characters` on its save cycle, logout and drop (`server/store.lua` `StoreData`). Keep custom data small and JSON-safe (no vectors or functions), and seed its default via `Characters:Creating` middleware. `States` entries starting with `SCRIPT` are stripped on save, so use that prefix for session-only flags.

## State: flags, character mirror, entity state

`plsr.State` (core `sv_state.lua` / `cl_state.lua`, with local mirrors in `sh_pulsar.lua` for speed).

**Client:**
- `plsr.State.flags.<key>` read/write (writes sync to the server). Common keys: `loggedIn`, `onDuty` (job id or false), `isDead`, `isCuffed`, `doingAction`, `phoneOpen`, `inventoryOpen`, `inTrunk`, `position`, `ID` (server id).
- `plsr.State.character.<key>` is a **read-only** mirror of the character (`SID`, `First`, `States`...). Writing errors out.
- `plsr.State.player.<key>` is a read-only account mirror.
- `plsr.State:SetPublicClientFlag(key, value)` makes it visible to others via `plsr.State:GetPublicFlag(serverId, key)`.
- `plsr.State:Watch(namespace, key, cb)` runs `cb` on change.

**Server:**
- `plsr.State:Player(source).<key>` reads/writes that player's flags (`onDuty`, `isDead`, `isCuffed`...).
- `plsr.State:SetPublicFlag(source, key, value)` and `plsr.State:SetPlayerFlag(source, key, value, serverOnly)`.

**Entity state (both sides):**
```lua
local es = plsr.State.Entity(vehicle)   -- callable proxy
es.towingVehicle = netId                -- write (syncs)
if es.VIN then ... end                  -- read
plsr.State.Entity:SetMulti(vehicle, { a = 1, b = 2 })
plsr.State.Entity:WatchKey("Locked", function(netId, value) ... end)   -- client
```

For world-wide values the framework also uses plain `GlobalState["Res:Key"]` (e.g. `GlobalState["TowTrucks:"..SID]`).

## Database

oxmysql, two equivalent styles in the codebase:

1. Direct oxmysql (most common, ~250 sites). Needs `server_script '@oxmysql/lib/MySQL.lua'`:
   ```lua
   local rows = MySQL.query.await("SELECT * FROM my_table WHERE sid = ?", { sid })
   local id   = MySQL.insert.await("INSERT INTO my_table (sid, data) VALUES (?, ?)", { sid, json.encode(t) })
   ```
2. Core wrapper, with logged errors and a `(success, result)` callback:
   ```lua
   plsr.Database:Query(sql, params, function(success, rows) ... end)   -- also :Single :Scalar :Insert :Update :Prepare :RawExecute
   plsr.Database:Transaction({ { query = "...", values = {...} }, ... }, function(success) end)
   ```

Resources create their own tables at startup with `CREATE TABLE IF NOT EXISTS` (see `pulsar_inventory/server/startup.lua`). JSON columns are stored as text: `json.encode` on write and `json.decode` on read. Always use `?` placeholders, never string-concatenate values.

## Logger

```lua
plsr.Logger:Info("MyRes", "Something happened", { console = true, file = true, database = true,
    discord = { embed = true, type = "info", webhook = GetConvar("discord_xxx_webhook", "") } }, extraData)
```
Levels: `Trace`, `Info`, `Warn`, `Error`, `Critical` (server and client). `Log` is legacy. The first arg is a component/category label, and the flags table chooses the sinks.

## Config files

Two patterns:

- **Shared global**: list `config.lua` in `shared_scripts` and define `Config = {...}`. It's simple, but the client can read all of it.
- **Loaded table** (pulsar_tow, pulsar_hud): `local Config = load(LoadResourceFile(GetCurrentResourceName(), "config/shared.lua"))()`, where the file ends in `return {...}`. Put `config/shared.lua` in `files({...})` so clients can load it, and keep `config/server.lua` (payouts, webhooks) **out** of `files` so it never ships to clients.

## Resource layout

```
pulsar_myres/
  fxmanifest.lua
  config/shared.lua        -- return { ... }   (in files())
  config/server.lua        -- return { ... }   (server-only secrets/payouts)
  client/*.lua             -- client_scripts { 'client/**/*.lua' }
  server/*.lua             -- server_scripts { 'server/**/*.lua' }
  ui/                      -- optional Svelte+Vite NUI; ship ui/dist/** in files() and ui_page
```
Manifest metadata convention: `name`, `description`, `author`, `version`, and optionally `github`/`url`.
