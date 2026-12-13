# Pulsar Framework skill for Claude Code

Teach [Claude Code](https://claude.com/claude-code) how to write code for **[Pulsar Framework](https://github.com/PulsarFW)**, the FiveM roleplay framework built on `plsr` and `pulsar_core`.

Claude knows almost nothing about Pulsar out of the box. It guesses QBCore-style or made-up functions that don't exist. With this skill installed, Claude:

- **learns your server first.** On first use it reads your server and notes everything you changed compared with stock Pulsar: edited resources, extra functions, removed ones, custom items. Your server's code then wins over the docs.
- **only uses calls that really exist.** It looks up every Pulsar function, callback, event and item in an index built from the official PulsarFW source before using it.
- **checks its own work.** A built-in checker catches wrong function names, client/server mix-ups, `:` vs `.` mistakes, typo'd event and callback names, leftover QBCore/ESX/ox code, and exploitable money or item handlers.
- **knows how Pulsar does things.** It has step-by-step guides for phone apps, jobs, shops, stashes, crafting benches, doors, vendors, items, commands and NUIs, plus conversion tables for porting QBCore / Qbox / ESX / ox scripts.

---

## Install (2 minutes)

You need **[Claude Code](https://claude.com/claude-code)** and **[Python 3.9 or newer](https://www.python.org/downloads/)**. On Windows, tick "Add python.exe to PATH" in the Python installer.

**1. Put the skill in your Claude skills folder**

With git:
```bash
git clone https://github.com/xDev05x/Pulsar-Claude-Skill ~/.claude/skills/pulsar-framework
```

Without git: click **Code → Download ZIP** on this page, unzip it, rename the folder to `pulsar-framework` and move it into your skills folder:

| System | Skills folder |
|---|---|
| Windows | `C:\Users\<you>\.claude\skills\` |
| macOS / Linux | `~/.claude/skills/` |

`SKILL.md` must sit directly inside the `pulsar-framework` folder: `.claude/skills/pulsar-framework/SKILL.md`.

**2. Restart Claude Code.**

**3. Open your server folder in Claude Code and ask for something**, for example:

> Make a resource that lets mechanics craft repair kits at a bench in their shop.

Claude starts by reading your server (about 10–30 seconds, only on first use), tells you what it found, and then writes code that fits your server.

That's it. You don't need to run anything yourself.

---

## Things to ask

- "Add a `gold_watch` item that players can sell to a pawn shop NPC."
- "Make a phone app that shows the player's job and duty status."
- "Port this QBCore script to Pulsar." (paste or point at the folder)
- "Review `pulsar_mything` for bugs and exploits."
- "Why does my server log say `plsr.Banking never became available`?"
- "Add a job called Pizza Delivery with a stash and a crafting bench."

You can also call the skill directly with `/pulsar-framework`.

---

## After you change your server

Claude checks whether your server changed since it last read it, and re-reads it when needed. To do it yourself:

```bash
python ~/.claude/skills/pulsar-framework/scripts/pulsar_setup.py refresh
```

Use `python ~/.claude/skills/pulsar-framework/scripts/pulsar_setup.py` (no arguments) to see what it knows about your server.

## Your server stays private

What the skill learns about your server is saved **outside** the skill folder, in `~/.claude/pulsar-framework-local/` (Windows: `C:\Users\<you>\.claude\pulsar-framework-local\`). Sharing, zipping or re-uploading the skill folder never includes anything from your server. To make the skill forget your server, delete that folder. To store it somewhere else, set the environment variable `PULSAR_SKILL_LOCAL` to a folder path.

Everything runs on your computer. Setup and the checker never connect to the internet (only the maintainers' `update_upstream.py` does, to download PulsarFW).

## Updating the skill

With git: `git -C ~/.claude/skills/pulsar-framework pull`. Without git: download the new ZIP and replace the folder. Your server profile is kept, because it lives outside the folder.

---

## Using the checker yourself

```bash
python ~/.claude/skills/pulsar-framework/scripts/pulsar_check.py path/to/my_resource
```

| Code | Level | Meaning |
|---|---|---|
| P001 / P002 | ERROR | That component / function doesn't exist |
| P003 | ERROR | Function exists, but only on the other side (client vs server) |
| P004 | ERROR / WARN | `:` vs `.` mix-up: every argument shifts by one |
| P010 | WARN | `plsr` used at the top of a file instead of inside a thread or handler |
| P020 / P021 | WARN | Leftover QBCore / ESX / ox / old Mythic code |
| P030 | WARN | Money or items granted from values the client sent (exploitable) |
| P040 / P041 | ERROR | Bad `plsr.Execute:Client` target |
| P050 | WARN | Callback that nothing registers: the caller waits forever |
| P051 | WARN | Item that isn't defined anywhere |
| P052 / P053 | WARN | Event name that looks like a typo of a real one |
| L001 / L002 | WARN | Only with `--lua55`: won't load on the FiveM Enhanced server (Lua 5.5). Off by default, since Pulsar targets legacy FiveM |
| M001–M004 | ERROR / WARN | Missing manifest lines (Pulsar header, `lua54`, oxmysql) |

It exits with code 1 if it found any ERROR, so you can use it in CI. It reads code; it can't run the game, so still test in game.

## Troubleshooting

- **Claude doesn't use the skill.** Check the folder is `.claude/skills/pulsar-framework/SKILL.md`, then restart Claude Code. Asking with `/pulsar-framework` always loads it.
- **`python` is not recognised.** Install Python 3.9+ and tick "Add to PATH", or use `py` (Windows) / `python3` (macOS, Linux).
- **"no pulsar_core found".** Point setup at the folder that holds your server's resources: `python scripts/pulsar_setup.py init "D:/MyServer/txData/MyServer.base/resources"`.
- **Several servers on one PC.** The profile describes one server at a time. Run `init` with the server you're working on.
- **A warning that is fine.** An item from your database's `custom_items` table shows as P051, for example. Claude will tell you when a warning doesn't apply.

---

## What's inside

```
SKILL.md                    instructions Claude reads
references/
  api-index.md              every Pulsar component function (generated from PulsarFW source)
  names-index.md            every callback, event, item and default job (generated)
  api-names.json            the same, for the scripts
  upstream-files.json       fingerprints of stock files, to spot what a server edited
  recipes.md                step-by-step: phone app, job, shop, stash, crafting bench, door, vendor
  core-concepts.md, events.md, gameplay-apis.md, porting.md
scripts/
  pulsar_setup.py           reads your server (first use / refresh / status)
  pulsar_check.py           the checker
  build_api_index.py        builds the indexes
  update_upstream.py        maintainers: refresh the bundled index from GitHub
assets/resource-template/   a clean starting resource
tests/                      self-test: python tests/run_tests.py
```

## Contributing

Found a wrong function, a bad suggestion or a checker false positive? Open an issue with the code and what you expected. Pull requests are welcome.

- Run `python tests/run_tests.py` before sending a change. It must print `PASS`.
- To refresh the index after PulsarFW updates: `python scripts/update_upstream.py ../pulsarfw-upstream`, then run the tests and note the change in `CHANGELOG.md`.
- Keep the skill framework-generic. Nothing specific to one server belongs in this repository.

## License

The skill's own files (scripts, docs, template) are under the [MIT License](LICENSE). The generated indexes list names, signatures and file locations from the [PulsarFW](https://github.com/PulsarFW) repositories, which are free to use under the Pulsar Framework License. It's made by a Pulsar Framework developer as a free tool for the community, and lives outside the official PulsarFW resource repositories.
