package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestWindowsCollection(t *testing.T) {
	lib, _, _ := fixture(t)
	first := lib.tracks[0]
	first.AlbumID = ""
	first.ArtistID = ""
	first.Playlist = ""
	first.Track = 0
	second := &asset{listing: listing{metadata: first.metadata}}
	second.SongID = "2345"
	second.Country = "cn"
	if err := lib.add(second); err != nil {
		t.Fatal(err)
	}
	album := `{"albumData":{"id":"93","type":"albums"},"tracks":[{"trackData":{"id":"1234","attributes":{"trackNumber":3,"name":"不能覆盖"},"relationships":{"artists":{"data":[{"id":"95"}]}}}},{"id":"2345","attributes":{"trackNumber":1}},{"id":"9000"}]}`
	playlist := `{"albumData":{"type":"playlists","id":"pl.unit-test"},"tracks":[{"trackData":{"id":"2345"}},{"id":"1234"},{"id":"1234"}]}`
	for _, text := range []string{album, "ignored\nAMDL_JSON_START\n" + playlist + "\nAMDL_JSON_END\n"} {
		if err := lib.importCollection(strings.NewReader(text)); err != nil {
			t.Fatal(err)
		}
	}
	refs := []ref{{"album", "cn", "93"}, {"artist", "cn", "95"}, {"song", "cn", "9000"}, {"playlist", "cn", "pl.unit-test"}, {"song", "us", "2345"}}
	if counts := fmt.Sprint(lib.availability(refs).Counts); counts != "[2 1 0 2 0]" {
		t.Fatal(counts)
	}
	page := lib.search(requestFilter{References: refs[3:4]})
	if page.Total != 2 || page.Items[0].SongID != "2345" || page.Items[1].Title != "晚风" || page.Items[1].Playlist != "pl.unit-test" {
		t.Fatal("playlist order or existing fields changed")
	}
	if first.Playlist != "" || first.Track != 3 || first.AlbumID != "93" {
		t.Fatal("published data mutated")
	}
	if page := lib.search(requestFilter{References: refs}); page.Unmatched != 2 || page.Total != 2 {
		t.Fatal("unavailable songs added")
	}
	for _, bad := range []string{album, "{}", "AMDL_JSON_START\n{}", `{"albumData":{"id":"65"},"tracks":[{"id":"999"},{"id":"../bad"}]}`} {
		if lib.importCollection(strings.NewReader(bad)) == nil {
			t.Fatal("invalid or duplicate collection")
		}
	}
}

func TestPagedSelection(t *testing.T) {
	l := library{index: make(map[string]*asset)}
	for i := 0; i < 106; i++ {
		a := &asset{listing: listing{metadata: metadata{Title: "测试", SongID: fmt.Sprint(i/2 + 1), AlbumID: "888", Format: "FLAC", Size: 1000}}}
		if err := l.add(a); err != nil {
			t.Fatal(err)
		}
	}
	refList := []ref{{"album", "us", "888"}}
	if l.availability(refList).Counts[0] != 53 {
		t.Fatal("formats counted as songs")
	}
	for n, want := range []int{50, 50, 6} {
		p := l.search(requestFilter{References: refList, Offset: 50 * n})
		if p.Total != 106 || p.Offset != 50*n || len(p.Items) != want || p.Unmatched != 0 {
			t.Fatal("page mismatch")
		}
	}
}
