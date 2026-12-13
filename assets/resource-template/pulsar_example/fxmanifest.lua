fx_version 'cerulean'
game 'gta5'

name 'Pulsar Example'
description 'Starter resource: component, callback, item use, target zone, command'
author 'You'
version 'v1.0.0'

-- Pulsar header: error reporting, the plsr proxy, anti-cheat check
client_script '@pulsar_core/components/cl_error.lua'
shared_script '@pulsar_core/core/sh_pulsar.lua'
client_script '@pulsar_pwnzor/client/check.lua'
server_script '@oxmysql/lib/MySQL.lua' -- remove if you don't touch the database

-- config/shared.lua is loaded by both sides via LoadResourceFile, so clients need it
-- config/server.lua is deliberately NOT listed: it never ships to clients
files({
	'config/shared.lua',
})

client_scripts({
	'client/**/*.lua',
})

server_scripts({
	'server/**/*.lua',
})

lua54 'yes'
