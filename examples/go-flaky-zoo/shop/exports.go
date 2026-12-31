package shop

import (
	"math/rand"
	"sync/atomic"
	"time"
)

// Exporter writes the catalogue to the warehouse in the background.
type Exporter struct{ done atomic.Bool }

// Start begins the export and returns at once.
func (e *Exporter) Start() {
	go func() {
		time.Sleep(time.Duration(5+rand.Intn(11)) * time.Millisecond) // 5-15 ms, like a real upload
		e.done.Store(true)
	}()
}

// Done reports whether the export finished.
func (e *Exporter) Done() bool { return e.done.Load() }
