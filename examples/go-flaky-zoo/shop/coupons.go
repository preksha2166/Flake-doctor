package shop

import (
	"fmt"
	"math/rand"
)

// NewCodes makes n coupon codes.
func NewCodes(n int) []string {
	codes := make([]string, n)
	for i := range codes {
		codes[i] = fmt.Sprintf("SAVE%03d", rand.Intn(1000))
	}
	return codes
}
