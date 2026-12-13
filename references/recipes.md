# Recipes: adding common things to a Pulsar server

Step-by-step guides for the things people ask for most, worked out from how stock PulsarFW does them. Paths are inside the named resource. If the server's profile says that resource is **edited** (`differences.md`), open the server's copy first: the shapes below are upstream's.

## Contents
- [A phone app](#a-phone-app)
- [A job (employer, grades, permissions)](#a-job)
- [A shop that sells items](#a-shop)
- [A stash (shared storage zone)](#a-stash)
- [A crafting bench](#a-crafting-bench)
- [A door lock](#a-door-lock)
- [A ped vendor](#a-ped-vendor)
- Items, usable items, commands, target zones, menus: see `gameplay-apis.md`

---

## A phone app

The phone is **one Svelte app with every app built in**. There is no plugin API: a new app means editing `pulsar_phone` itself and rebuilding its UI. (`pulsar_laptop` works the same way for laptop apps.)

1. **Register the app**: add an entry to `_appData` in `server/data.lua`:
   ```lua
   {
       name = "myapp",              -- id used everywhere below
       storeLabel = "My App", label = "My App",
       icon = "star",               -- Font Awesome name
       color = "#1e88e5",
       params = "",
       hidden = false,
       canUninstall = true,         -- false = preinstalled on every new character, can't be removed
       store = true,                -- listed in the app store
       unread = 0,
       -- optional: who may install it (pulsar_phone server/component.lua IsAppUnlocked)
       -- restricted = { job = { police = 0 } }                  -- jobId = minimum grade level
       -- restricted = { state = "ACCESS_MYAPP" }               -- a character States flag
       -- restricted = { phonePermission = { app = "x", permission = "y" } }
       -- restricted = { repuation = "Mining", repuationAmount = 2 }   -- spelled this way in stock code
       -- internal = { { app = "view", params = ":id" } },      -- sub-routes
   },
   ```
   New characters get every app with `canUninstall = false`; existing characters install from the store. To push an app onto a character from code: `char:SetData("Apps", plsr.Phone.Store.Install:Do("myapp", char:GetData("Apps"), "force"))` (server; see `server/apps/chopper.lua`).
2. **Server logic**: new file `server/apps/myapp.lua` (the manifest already loads `server/apps/**/*.lua`). Register callbacks inside the phone's own hook so they exist when the phone is ready:
   ```lua
   AddEventHandler("Phone:Server:RegisterCallbacks", function()
       plsr.Callbacks:RegisterServerCallback("Phone:MyApp:GetData", function(source, data, cb)
           local char = plsr.Fetch:CharacterSource(source)
           if not char or not plsr.Phone:IsAppUnlocked(source, "myapp") then return cb(false) end
           cb({ hello = char:GetData("First") })
       end)
   end)
   ```
3. **Client bridge**: new file `client/apps/myapp.lua`. The UI calls NUI callbacks; forward them to the server:
   ```lua
   RegisterNUICallback("MyApp:GetData", function(data, cb)
       plsr.Callbacks:ServerCallback("Phone:MyApp:GetData", data, cb)
   end)
   ```
4. **UI**: in `ui/src/lib/`:
   - `nui.ts`: add to the `Nui` object: `myAppGetData: () => sendJson<MyData | false>('MyApp:GetData', {}, MOCK_VALUE),` (the third argument is what the browser dev preview returns).
   - `apps/myapp/MyAppApp.svelte`: the screen. Copy a small app such as `apps/chopper/ChopperApp.svelte` (Svelte 5 runes: `$state`, `$effect`; primitives in `../../primitives/`).
   - `containers/Shell.svelte`: import the component and add a branch: `{:else if navState.app === 'myapp'} <MyAppApp />`.
5. **Build**: in `pulsar_phone/ui`, `bun install` (first time) then `bun run build` (or npm). The game loads `ui/dist`; an unbuilt change does nothing.
6. **Notify into the app** from the server: `plsr.Phone.Notification:Add(source, "Title", "Body", os.time(), 6000, "myapp", { view = "" }, {})`.

## A job

Jobs are database rows seeded from Lua files in `pulsar_jobs/config/defaultJobs/` (the manifest loads `config/defaultJobs/*.lua`). One file per job:

```lua
table.insert(_defaultJobData, {
    Type = "Company",            -- or "Government"
    LastUpdated = 1765000000,    -- os.time() when you last edited this entry
    Id = "myjob",
    Name = "My Business",
    Salary = 600,
    SalaryTier = 1,
    Grades = {
        { Id = "employee", Name = "Employee", Level = 1, Permissions = { JOB_STORAGE = true, JOB_CRAFTING = true } },
        { Id = "owner", Name = "Owner", Level = 99, Permissions = {
            JOB_MANAGEMENT = true, JOB_MANAGE_EMPLOYEES = true, JOB_HIRE = true, JOB_FIRE = true,
            JOB_STORAGE = true, JOB_CRAFTING = true,
            BANK_ACCOUNT_MANAGE = true, BANK_ACCOUNT_WITHDRAW = true, BANK_ACCOUNT_DEPOSIT = true,
            BANK_ACCOUNT_TRANSACTIONS = true, BANK_ACCOUNT_BILL = true, BANK_ACCOUNT_BALANCE = true,
        } },
    },
})
```
- **`LastUpdated` matters.** On start, pulsar_jobs inserts jobs that aren't in the database and replaces a stored job only when the file's `LastUpdated` is newer (`server/startup.lua`). Edit a job without raising it and the server keeps the old version.
- Jobs with several locations use `Workplaces = { { Id = "...", Name = "...", Grades = { ... } } }` in place of `Grades` (see `medical.lua`, `police.lua`).
- Permission keys are free-form strings checked with `plsr.Jobs.Permissions:HasPermissionInJob(source, "myjob", "MY_KEY")`. Stock keys come from the files in `config/defaultJobs`; reuse them where they fit.
- Hire from code: `plsr.Jobs:GiveJob(stateId, "myjob", workplaceId or false, "employee")`.
- Duty, job checks and menu `jobPerms`: `gameplay-apis.md` → Jobs & duty.

## A shop

Stock shops are NPCs plus an inventory "entity" that sells a list of items (all in `pulsar_inventory`):
1. **Item list**: `config.lua` → `Config.ShopItemSets[<n>] = { "water", "sandwich", ... }` (item names; prices come from each item's `price`).
2. **Shop type**: `server/data/entitys.lua` → an entry `{ id = <unique number>, slots = 40, capacity = 200, shop = true, itemSet = <n>, name = "My Shop" }`, optionally `restriction = { job = { id = "police", duty = true } }`.
3. **Location**: `server/data/shops.lua` → `_shops` entry: `{ name = "My Shop", entityId = <id from step 2>, icon = "shop", npc = "a_m_m_indian_01", blip = { sprite = 52, color = 69, scale = 0.4 }, coords = { x =, y =, z =, h = } }`.
4. Restart pulsar_inventory. Sales pay into a bank account (`shop_bank_accounts` table, else the default org account).

For a shop owned by players, pulsar_inventory has `player_shops` (`server/player_shops.lua`); for an NPC that sells a few things with stock limits, use a [ped vendor](#a-ped-vendor).

## A stash

A stash is a zone plus an inventory. Register it on the server; every client builds the zone from GlobalState:
```lua
-- server, inside CreateThread or a startup handler
plsr.Inventory.Poly:Create({
    id = "myjob_fridge",
    type = "box",                                   -- "box" | "poly" (points = {...}) | "circle" (radius =)
    coords = vector3(x, y, z), length = 1.0, width = 2.2,
    options = { heading = 320, minZ = z - 1.0, maxZ = z + 1.5 },
    data = {
        business = "myjob",                         -- job that may open it (pulsar_restaurant convention)
        inventory = { invType = 78, owner = "myjob_fridge" },
    },
})
```
`invType` must be an entity id in `pulsar_inventory/server/data/entitys.lua` (it sets slots and capacity); add your own entry for a new size. `owner` is the stash's unique key: two zones with the same owner share contents. pulsar_restaurant's `config/server/restaurants/*.lua` → `Storage` are working examples.

## A crafting bench

```lua
-- server
plsr.Crafting:RegisterBench("myjob_prep", "Prep Table", {
    actionString = "Preparing", icon = "utensils",
    poly = { coords = vector3(x, y, z), w = 1.8, l = 0.8,
             options = { name = "myjob_prep", heading = 320, minZ = z - 1, maxZ = z + 1.5 } },
    -- or ped = { model = "s_m_m_gardener_01", task = "WORLD_HUMAN_LEANING" } (see crafting_config.lua)
}, { x = x, y = y, z = z, h = 320 }, {
    job = { id = "myjob", reqDuty = true },        -- or shared = true, char = <SID>, rep = {...}, interior = ...
}, {
    { result = { name = "beef_taco", count = 4 },
      items = { { name = "taco_beef", count = 2 }, { name = "taco_tortilla", count = 4 } },
      time = 3000, animation = "mechanic" },
})
```
- Signature: `RegisterBench(id, label, targeting, location, restrictions, recipes, canUseSchematics, isPubSchemTable)`.
- A recipe whose `result.name` isn't a known item is **silently dropped**: confirm every item in `names-index.md` or the server's items.
- The job restriction reads `reqDuty` (stock pulsar_restaurant passes `onDuty`, which is ignored) and checks the `JOB_CRAFTING` permission unless you set `permissionKey`.
- Fixed public benches can also be config: `pulsar_inventory/crafting_config.lua` → `CraftingTables`.

## A door lock

Doors are rows in the `doors` database table, not Lua config (pulsar_doors README). Two ways:
- **In game** (normal): the admin panel's door editor creates, edits and deletes them live.
- **From code** (a resource that ships its own doors):
  ```lua
  -- server; returns the new id or false
  plsr.Doors:CreateDoor({
      identifier = "myjob_backdoor", label = "My Job back door", type = "standard", category = "misc",
      locked = true, autoRate = 10.0, canLockpick = false,
      doors = { { model = -1960292781, coords = { x = x, y = y, z = z } } },   -- two entries for a double door
      restricted = { { type = "job", job = "myjob", workplace = false, gradeLevel = 0, reqDuty = false, jobPermission = false } },
      -- other restriction types: { type = "character", SID = 123 }, { type = "propertyData", key = ..., value = ... }
  })
  ```
  `identifier` is unique: check `plsr.Doors:GetDoor("myjob_backdoor")` first so a restart doesn't try to insert it twice.
- Lock state: `plsr.Doors:SetLock("myjob_backdoor", true)`, `plsr.Doors:IsLocked(id)` (server; ids may be the identifier string). Lock state is in memory: after a restart each door returns to its saved `locked`.

## A ped vendor

An NPC that sells a fixed list, with stock (pulsar_pedinteraction):
```lua
-- server
plsr.Vendor:Create("MyVendor", "ped", "Vendor Name", `S_M_M_Paramedic_01`, {
    coords = vector3(x, y, z), heading = 90.0, scenario = "WORLD_HUMAN_CLIPBOARD",
}, {
    { id = 1, item = "bandage", price = 50, qty = 20, vpn = false },
}, "dollar-sign", "View Offers")
-- (id, type, name, model, position, items, iconOverride, labelOverride, isUnique, isGlobalUnique,
--  isIllegal, stockTimeDelay, restock)
```
Working examples: `pulsar_damage/server/hospital/component.lua`, `pulsar_drugs/server/meth/main.lua`. Register it after the inventory has loaded (inside a startup handler, as `pulsar_phone/server/apps/chopper.lua` does).
