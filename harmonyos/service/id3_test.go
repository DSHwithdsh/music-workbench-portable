package main

import (
	"bytes"
	"testing"
)

func TestID3Metadata(t *testing.T) {
	for _, v := range []byte{3, 4} {
		data := []byte{'I', 'D', '3', v, 0, 0, 0, 0, 0, 0}
		add := func(tag, body string) {
			data = append(data, []byte(tag)...)
			data = append(data, 0, 0, 0, byte(len(body)), 0, 0)
			data = append(data, []byte(body)...)
		}
		add("TIT2", "\x03风与海")
		add("TPE1", "\x01\xff\xfe\x77\x6d")
		add("TPE2", "\x02\x6d\x77")
		add("TALB", "\x00Caf\xe9")
		add("TRCK", "\x003/12")
		add("TPOS", "\x001/2")
		add("TXXX", "\x03adamId\x009000000000000000001")
		n := len(data) - 10
		data[9], data[8] = byte(n&127), byte(n>>7)
		check := func(in []byte) metadata {
			m := metadata{}
			readID3(bytes.NewReader(in), int64(len(in)), in[:10], &m)
			return m
		}
		m := check(data)
		if m.Title != "风与海" || m.AlbumArtist != "海" || m.Album != "Café" || m.Artist != "海" || m.Track != 3 || m.Disc != 1 || m.SongID != "9000000000000000001" {
			t.Fatal(m)
		}
		if check(data[:len(data)-1]).SongID != "" {
			t.Fatal("truncated tag accepted")
		}
		data[5] = 0x80
		if check(data).Title != "" {
			t.Fatal("unexpected flags")
		}
		data[5], data[6] = 0, 0x81
		if check(data).Title != "" {
			t.Fatal("invalid tag length")
		}
	}
	if id3Text([]byte{1, 1, 2}) != "" || id3Text([]byte{2, 2}) != "" || id3Text([]byte{3, 0xff}) != "" {
		t.Fatal("invalid text")
	}
}
