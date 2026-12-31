package shop

// Currency is the store's currency. Admin screens change it at runtime.
var Currency = "USD"

// SwitchStore changes the store's currency for everyone.
func SwitchStore(currency string) { Currency = currency }
