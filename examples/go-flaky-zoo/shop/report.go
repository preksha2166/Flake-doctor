package shop

import (
	"fmt"
	"time"
)

// now is the clock reports use.
var now = time.Now

// Report is a daily sales report with a header and a footer stamp.
type Report struct {
	Header, Footer string
	Lines          []string
}

// BuildReport renders the report; building the lines takes a while.
func BuildReport(sales []int) Report {
	r := Report{Header: now().Format("2006-01-02 15:04:05")}
	for i, s := range sales {
		r.Lines = append(r.Lines, fmt.Sprintf("%d: %d", i, s))
		time.Sleep(15 * time.Millisecond) // formatting a real report row is slow
	}
	r.Footer = now().Format("2006-01-02 15:04:05")
	return r
}
