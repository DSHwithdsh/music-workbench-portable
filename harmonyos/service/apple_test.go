package main

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
)

type catalogRoundTrip func(*http.Request) (*http.Response, error)

func (fn catalogRoundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return fn(r) }

func TestPublicCatalogLookup(t *testing.T) {
	const row = `{"kind":"song","trackId":9000000000000000312,"collectionId":9200000000000000312,"artistId":123,"trackName":"落日回旋","artistName":"合成音源","trackTimeMillis":192000,"previewUrl":"https://example.invalid/ignored","artworkUrl100":"https://example.invalid/ignored"}`
	const link = "https://music.apple.com/cn/album/合成/9200000000000000312?i=9000000000000000312&tracking=unused"
	var calls int
	body := `{"results":[` + row + `]}`
	status := 200
	client := &http.Client{Transport: catalogRoundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		if r.Method != "GET" || r.URL.String() != "https://itunes.apple.com/lookup?id=9000000000000000312&country=cn&entity=song&limit=200" || r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" {
			t.Fatal("unexpected destination or private headers")
		}
		return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(body)), Header: make(http.Header)}, nil
	})}
	songs, err := lookupSongs(context.Background(), client, link)
	m := songs["9000000000000000312"]
	if err != nil || len(songs) != 1 || calls != 1 || m.DurationMS != 192000 || m.Country != "cn" || m.ArtistID != "123" || m.Title != "落日回旋" {
		t.Fatal(err, m)
	}
	for _, bad := range []string{"", "https://music.apple.com/cn/playlist/p/pl.synthetic", "https://music.apple.com.evil.invalid/cn/song/123", "http://music.apple.com/cn/song/123"} {
		if _, err := lookupSongs(context.Background(), client, bad); err == nil || calls != 1 {
			t.Fatal("accepted invalid input")
		}
	}
	for _, test := range []string{`{}`, `{"results":[{}]}`, `{bad}`, strings.Repeat("x", 2<<20+1),
		strings.Replace(body, "192000", "0", 1), strings.Replace(body, "920000", "921000", 1), strings.Replace(body, "900000", "909000", 1),
		`{"results":[` + row + "," + strings.Replace(row, "192000", "30000", 1) + `]}`} {
		body = test
		if _, err := lookupSongs(context.Background(), client, link); err == nil {
			t.Fatal("accepted invalid response")
		}
	}
	status = 403
	if _, err := lookupSongs(context.Background(), client, link); err == nil {
		t.Fatal("accepted non-200")
	}
}
