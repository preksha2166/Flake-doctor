package shop

// UniqueTags drops duplicate tags, keeping the first occurrence of each.
func UniqueTags(tags []string) []string {
	seen := map[string]bool{}
	for _, t := range tags {
		seen[t] = true
	}
	out := make([]string, 0, len(seen))
	for t := range seen {
		out = append(out, t)
	}
	return out
}
