package main

import (
	"os"
	"path/filepath"
	"testing"
)

// A pinned, optional offline test supplies a genuine upstream serialization of synthetic metadata.
func TestPublishedMetadata(t *testing.T) {
	dir := os.Getenv("MWB_INTEROP_DIR")
	if dir == "" {
		t.Skip("optional upstream fixture not supplied")
	}
	lib, err := loadLibrary(config{folder: dir, artifacts: filepath.Join(dir, "events.jsonl")})
	if err != nil {
		t.Fatal(err)
	}
	defer lib.root.Close()
	for kind, id := range map[string]string{"song": "9000000000000000004", "album": "9200000000000000002", "artist": "9100000000000000001", "playlist": "pl.mwb-qa"} {
		got := lib.search(requestFilter{References: []ref{{Kind: kind, Country: "us", ID: id}}})
		if got.Total != 1 || len(got.Items) != 1 || got.Unmatched != 0 {
			t.Fatalf("mismatch for %s", kind)
		}
		row := got.Items[0]
		if row.Format != "ALAC" || row.Rate != 44100 || row.Bits != 16 || row.Title != "远山" || row.Artist != "合成音源" || row.Album != "城市声场" || row.Track != 1 || row.Disc != 1 {
			t.Fatalf("bad media or metadata for %s", kind)
		}
	}
}
