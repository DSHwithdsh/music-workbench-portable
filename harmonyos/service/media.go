package main

import (
	"encoding/binary"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// Small bounded readers for existing exports. The native workbench checks the
// actual audio a second time before publishing anything under a music filename.
var invalidAudio = errors.New("不支持的音频或容器信息无效")
var be = binary.BigEndian
var le = binary.LittleEndian

func textIfEmpty(dst *string, s string) {
	if *dst == "" {
		*dst = clean(s)
	}
}
func numberIfEmpty(dst *int, s string) {
	if *dst == 0 {
		v, _ := strconv.Atoi(strings.SplitN(s, "/", 2)[0])
		*dst = v
	}
}
func readTags(f *os.File, n int64, path string, m *metadata) error {
	return readMedia(f, n, path, m, nil)
}
func readMedia(f *os.File, n int64, path string, m *metadata, clock *mp4Clock) error {
	var b [44]byte
	if _, err := f.ReadAt(b[:], 0); err != nil {
		return invalidAudio
	}
	ext := strings.ToLower(filepath.Ext(path))
	switch {
	case ext == ".wav" && string(b[:4]) == "RIFF" && string(b[8:12]) == "WAVE":
		m.Format = "WAV"
		if string(b[12:16]) == "fmt " {
			m.Rate = int(le.Uint32(b[24:]))
			m.Bits = int(le.Uint16(b[34:]))
		}
	case ext == ".flac" && string(b[:4]) == "fLaC" && b[4]&127 == 0 && b[5] == 0 && b[6] == 0 && b[7] == 34:
		m.Format = "FLAC"
		w := be.Uint64(b[18:26])
		m.Rate = int(w >> 44)
		m.Bits = int((w>>36)&31) + 1
		if b[4]&128 == 0 {
			readVorbis(f, n, m)
		}
	case ext == ".mp3" && (string(b[:3]) == "ID3" || b[0] == 255 && b[1]&0xe0 == 0xe0):
		m.Format = "MP3"
		if string(b[:3]) == "ID3" {
			readID3(f, n, b[:10], m)
		}
	case ext == ".m4a" && string(b[4:8]) == "ftyp":
		mr := mp4Reader{f: f, left: 2048, budget: 65536, clock: clock}
		if !mr.boxes(0, n, 0, false, m) || m.Format == "" {
			return invalidAudio
		}
	default:
		return invalidAudio
	}
	return nil
}

func readVorbis(f io.ReaderAt, size int64, m *metadata) {
	var head [4]byte
	off := int64(42)
	for i := 0; i < 64 && off+4 <= size; i++ {
		if _, err := f.ReadAt(head[:], off); err != nil {
			return
		}
		length := int64(be.Uint32(head[:]) & 0xffffff)
		off += 4
		if off+length > size {
			return
		}
		if head[0]&127 == 4 {
			if length > 1<<20 {
				return
			}
			content := make([]byte, length)
			if _, err := f.ReadAt(content, off); err != nil {
				return
			}
			field := func() string {
				if len(content) < 4 {
					content = nil
					return ""
				}
				n := int(le.Uint32(content))
				if n > len(content)-4 {
					content = nil
					return ""
				}
				v := content[4 : n+4]
				content = content[4+n:]
				if n > 4096 {
					return ""
				}
				return string(v)
			}
			field()
			if len(content) < 4 {
				return
			}
			total := int(le.Uint32(content))
			content = content[4:]
			for k := 0; k < total && k < 512 && len(content) >= 4; k++ {
				key, value, ok := strings.Cut(field(), "=")
				if !ok {
					continue
				}
				switch strings.ToUpper(key) {
				case "ARTIST":
					textIfEmpty(&m.Artist, value)
				case "TITLE":
					textIfEmpty(&m.Title, value)
				case "ALBUMARTIST", "ALBUM ARTIST":
					textIfEmpty(&m.AlbumArtist, value)
				case "ALBUM":
					textIfEmpty(&m.Album, value)
				case "ADAMID", "CNID":
					textIfEmpty(&m.SongID, value)
				case "COLLECTIONID", "PLID":
					textIfEmpty(&m.AlbumID, value)
				case "ARTISTID", "ATID":
					textIfEmpty(&m.ArtistID, value)
				case "TRACKNUMBER":
					numberIfEmpty(&m.Track, value)
				case "DISCNUMBER":
					numberIfEmpty(&m.Disc, value)
				}
			}
			return
		}
		if head[0]&128 != 0 {
			return
		}
		off += length
	}
}

type mp4Reader struct {
	f      io.ReaderAt
	left   int
	budget int64
	clock  *mp4Clock
}

func (r *mp4Reader) boxes(lo, hi int64, depth int, inList bool, m *metadata) bool {
	if depth > 10 {
		return false
	}
	for lo+8 <= hi {
		if r.left <= 0 {
			return false
		}
		r.left--
		var h [16]byte
		if _, e := r.f.ReadAt(h[:8], lo); e != nil {
			return false
		}
		n := int64(be.Uint32(h[:]))
		start := lo + 8
		if n == 1 {
			if _, e := r.f.ReadAt(h[8:], start); e != nil {
				return false
			}
			n = int64(be.Uint64(h[8:]))
			start += 8
		}
		if n == 0 {
			n = hi - lo
		}
		if n < start-lo || n > hi-lo {
			return false
		}
		end := lo + n
		kind := string(h[4:8])
		lo = end
		if r.clock != nil && !inList && !r.clock.inspect(r.f, kind, start, end) {
			return false
		}
		switch kind {
		case "moov", "trak", "mdia", "minf", "stbl", "udta", "meta", "ilst", "stsd":
			if kind == "meta" {
				start += 4
			}
			if kind == "stsd" {
				start += 8
			}
			if start > end || !r.boxes(start, end, depth+1, kind == "ilst", m) {
				return false
			}
		case "alac", "mp4a":
			if kind == "alac" {
				m.Format = "ALAC"
			} else {
				m.Format = "AAC"
			}
			if end-start >= 28 {
				var a [28]byte
				if _, e := r.f.ReadAt(a[:], start); e != nil {
					return false
				}
				m.Rate = int(be.Uint16(a[24:]))
				if kind == "alac" {
					m.Bits = int(be.Uint16(a[18:]))
				}
			}
		case "enca", "drms", "encv", "sinf":
			return false
		default:
			if !inList || end-start < 16 || end-start > 4096 || end-start > r.budget {
				continue
			}
			r.budget -= end - start
			p := make([]byte, end-start)
			if _, e := r.f.ReadAt(p, start); e != nil || string(p[4:8]) != "data" {
				continue
			}
			t := int(be.Uint32(p))
			if t < 16 || t > len(p) {
				continue
			}
			d := p[16:t]
			switch kind {
			case "\xa9nam":
				textIfEmpty(&m.Title, string(d))
			case "\xa9ART":
				textIfEmpty(&m.Artist, string(d))
			case "\xa9alb":
				textIfEmpty(&m.Album, string(d))
			case "aART":
				textIfEmpty(&m.AlbumArtist, string(d))
			case "trkn", "disk":
				if len(d) >= 4 {
					num := int(be.Uint16(d[2:]))
					if kind == "trkn" && m.Track == 0 {
						m.Track = num
					} else if kind == "disk" && m.Disc == 0 {
						m.Disc = num
					}
				}
			case "cnID", "plID", "atID":
				var id uint64
				if len(d) == 4 {
					id = uint64(be.Uint32(d))
				} else if len(d) == 8 {
					id = be.Uint64(d)
				}
				if id == 0 {
					continue
				}
				value := strconv.FormatUint(id, 10)
				switch kind {
				case "cnID":
					textIfEmpty(&m.SongID, value)
				case "plID":
					textIfEmpty(&m.AlbumID, value)
				case "atID":
					textIfEmpty(&m.ArtistID, value)
				}
			}
		}
	}
	return true
}
