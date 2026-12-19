package main

import (
	"io"
	"strings"
	"unicode/utf16"
	"unicode/utf8"
)

// Read only small text frames. Never allocate or parse an attached picture,
// opaque data or a whole file while indexing the folder selected by the user.
func id3Length(field []byte) int64 {
	var size int64
	for _, n := range field {
		if n&128 != 0 {
			return -1
		}
		size = size<<7 | int64(n)
	}
	return size
}

func id3Text(raw []byte) string {
	if len(raw) < 2 {
		return ""
	}
	b := raw[1:]
	switch raw[0] {
	case 3:
		if utf8.Valid(b) {
			return string(b)
		}
	case 0:
		var out strings.Builder
		for _, v := range b {
			out.WriteRune(rune(v))
		}
		return out.String()
	case 1, 2:
		if len(b)%2 != 0 {
			return ""
		}
		little := false
		if raw[0] == 1 {
			if len(b) < 2 {
				return ""
			}
			switch be.Uint16(b) {
			case 0xfeff:
			case 0xfffe:
				little = true
			default:
				return ""
			}
			b = b[2:]
		}
		units := make([]uint16, len(b)/2)
		for j := range units {
			if little {
				units[j] = le.Uint16(b[2*j:])
			} else {
				units[j] = be.Uint16(b[2*j:])
			}
		}
		return string(utf16.Decode(units))
	}
	return ""
}

func readID3(r io.ReaderAt, size int64, head []byte, m *metadata) {
	if len(head) != 10 || head[3] != 3 && head[3] != 4 || head[5] != 0 {
		return
	}
	n := id3Length(head[6:])
	if n < 10 || n > size-10 {
		return
	}
	end := 10 + n
	pos := int64(10)
	var hdr [10]byte
	budget := int64(64 * 1024)
	for i := 0; i < 128 && pos+10 <= end && budget > 0; i++ {
		if _, err := r.ReadAt(hdr[:], pos); err != nil || hdr[0] == 0 {
			return
		}
		pos += 10
		length := int64(be.Uint32(hdr[4:8]))
		if head[3] == 4 {
			length = id3Length(hdr[4:8])
		}
		if length <= 0 || length > end-pos {
			return
		}
		start := pos
		pos += length
		if hdr[9] != 0 || length > 4096 || length > budget || hdr[0] != 'T' {
			continue
		}
		budget -= length
		payload := make([]byte, length)
		if _, err := r.ReadAt(payload, start); err != nil {
			return
		}
		value := strings.Trim(id3Text(payload), "\x00")
		first, rest, _ := strings.Cut(value, "\x00")
		switch string(hdr[:4]) {
		case "TIT2":
			textIfEmpty(&m.Title, first)
		case "TPE1":
			textIfEmpty(&m.Artist, first)
		case "TPE2":
			textIfEmpty(&m.AlbumArtist, first)
		case "TALB":
			textIfEmpty(&m.Album, first)
		case "TRCK":
			numberIfEmpty(&m.Track, first)
		case "TPOS":
			numberIfEmpty(&m.Disc, first)
		case "TXXX":
			value = strings.TrimPrefix(rest, "\ufeff")
			if !decimal.MatchString(value) {
				continue
			}
			switch strings.ToUpper(first) {
			case "ADAMID", "CNID":
				textIfEmpty(&m.SongID, value)
			case "PLID", "COLLECTIONID":
				textIfEmpty(&m.AlbumID, value)
			case "ATID", "ARTISTID":
				textIfEmpty(&m.ArtistID, value)
			}
		}
	}
}
