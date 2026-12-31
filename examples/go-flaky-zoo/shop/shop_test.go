package shop

import (
	"reflect"
	"testing"
	"time"
)

func TestCartTotal(t *testing.T) {
	items := []Item{{"pen", 150, 2}, {"pad", 425, 1}}
	if got := Total(items); got != 725 {
		t.Fatalf("Total = %d, want 725", got)
	}
}

func TestReportTimestamp(t *testing.T) {
	r := BuildReport([]int{3, 1, 4, 1, 5, 9, 2, 6, 5, 3})
	if r.Header != r.Footer {
		t.Fatalf("header %q and footer %q differ", r.Header, r.Footer)
	}
}

func TestExportFinishes(t *testing.T) {
	var e Exporter
	e.Start()
	time.Sleep(10 * time.Millisecond)
	if !e.Done() {
		t.Fatal("export still running")
	}
}

func TestUniqueTagsKeepsOrder(t *testing.T) {
	got := UniqueTags([]string{"sale", "new", "sale", "eco"})
	if want := []string{"sale", "new", "eco"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("UniqueTags = %v, want %v", got, want)
	}
}

func TestCodesAreUnique(t *testing.T) {
	seen := map[string]bool{}
	for _, c := range NewCodes(20) {
		if seen[c] {
			t.Fatalf("duplicate coupon code %s", c)
		}
		seen[c] = true
	}
}

func TestDefaultCurrency(t *testing.T) {
	if got := Price(1999); got != "19.99 USD" {
		t.Fatalf("Price = %q, want %q", got, "19.99 USD")
	}
}
