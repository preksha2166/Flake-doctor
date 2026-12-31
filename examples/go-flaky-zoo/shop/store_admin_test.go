package shop

import "testing"

func TestSwitchStoreToEuro(t *testing.T) {
	SwitchStore("EUR")
	if Currency != "EUR" {
		t.Fatalf("Currency = %q", Currency)
	}
}
