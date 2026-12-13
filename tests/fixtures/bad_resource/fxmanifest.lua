-- Test fixture: every line below the header is a deliberate mistake. Missing on purpose:
-- the sh_pulsar include (M001), lua54 (M002), the oxmysql include (M003), cl_error/pwnzor (M004).
fx_version 'cerulean'
game 'gta5'

client_scripts({ 'client/*.lua' })
server_scripts({ 'server/*.lua' })
