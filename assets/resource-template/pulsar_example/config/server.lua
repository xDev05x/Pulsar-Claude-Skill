-- server-only: prices and payouts must never come from the client
return {
	Prices = {
		water = 5,
		sandwich = 12,
	},
	Cooldown = 3, -- seconds between purchases
}
