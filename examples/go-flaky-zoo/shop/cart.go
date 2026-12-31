package shop

import "fmt"

// Item is one line in a cart.
type Item struct {
	Name  string
	Cents int
	Qty   int
}

// Total is the cart's total in cents.
func Total(items []Item) int {
	total := 0
	for _, it := range items {
		total += it.Cents * it.Qty
	}
	return total
}

// Price formats cents in the store's currency.
func Price(cents int) string {
	return fmt.Sprintf("%d.%02d %s", cents/100, cents%100, Currency)
}
