package main

import (
	"errors"
	"io"
	"os"
)

// Compare a separate expected duration with the audio container. This is a
// structural check, not a decoder. The HAP still validates the audio itself.
func verifyTrack(f *os.File, name string, a *asset) error {
	info, err := f.Stat()
	var tags metadata
	var clock mp4Clock
	if err != nil || info.Size() != a.Size || readMedia(f, a.Size, name, &tags, &clock) != nil || tags.Format != a.Format {
		return errors.New("文件不受支持或与声明的音频格式不符")
	}
	if !attachReference(&asset{listing: listing{metadata: tags}}, a.metadata) {
		return errors.New("音频中的曲目或专辑编号与来源不同")
	}
	var ms int64
	switch tags.Format {
	case "ALAC", "AAC":
		ms = clock.millis()
	case "WAV":
		ms = waveMillis(f, a.Size)
	case "FLAC":
		ms = flacMillis(f, a.Size)
	}
	if ms <= 0 || a.DurationMS <= 0 {
		return errors.New("无法核对整曲时长")
	}
	if !lengthMatches(ms, a.DurationMS) {
		return errors.New("实际时长与曲目不符，可能只有片段或版本不同")
	}
	return nil
}

func lengthMatches(ms, expected int64) bool {
	// Up to two seconds for long tracks, tighter for short pieces.
	slack := min(int64(2000), expected/20)
	return ms > 0 && expected > 0 && ms >= expected-slack && ms <= expected+slack
}

func millis(frames, rate uint64) int64 {
	if rate == 0 || rate > 768000 || frames == 0 || frames > rate*2147484 {
		return 0
	}
	return int64((frames*1000 + rate/2) / rate)
}

// Only ordinary, unfragmented audio-only M4A. Require the media time,
// timing table, packet count and available payload to agree. Skip artwork.
type mp4Clock struct {
	rate, duration, ticks, packets, sizes, payload, required uint64
	audio                                                    bool
}

func (c *mp4Clock) inspect(r io.ReaderAt, kind string, start, end int64) bool {
	n := end - start
	var b [32]byte
	read := func(size int64) bool {
		if n < size {
			return false
		}
		_, err := r.ReadAt(b[:size], start)
		return err == nil
	}
	switch kind {
	case "hdlr":
		if !read(12) {
			return false
		}
		if string(b[8:12]) == "soun" {
			if c.audio {
				return false
			}
			c.audio = true
		}
	case "mdhd":
		if c.rate != 0 || !read(20) {
			return false
		}
		switch b[0] {
		case 0:
			c.rate = uint64(be.Uint32(b[12:]))
			c.duration = uint64(be.Uint32(b[16:]))
		case 1:
			if !read(32) {
				return false
			}
			c.rate = uint64(be.Uint32(b[20:]))
			c.duration = be.Uint64(b[24:])
		default:
			return false
		}
		return c.rate > 0 && c.duration > 0
	case "stts":
		if c.packets != 0 || !read(8) || b[0] != 0 {
			return false
		}
		count := int64(be.Uint32(b[4:]))
		if count < 1 || count > 1<<18 || n != 8+count*8 {
			return false
		}
		buf := make([]byte, count*8)
		if _, err := r.ReadAt(buf, start+8); err != nil {
			return false
		}
		for len(buf) > 0 {
			num, delta := uint64(be.Uint32(buf)), uint64(be.Uint32(buf[4:]))
			if num == 0 || delta == 0 || c.packets+num > 1<<24 {
				return false
			}
			c.packets += num
			c.ticks += num * delta
			buf = buf[8:]
		}
	case "stsz":
		if c.sizes != 0 || !read(12) || b[0] != 0 {
			return false
		}
		fixed := uint64(be.Uint32(b[4:]))
		c.sizes = uint64(be.Uint32(b[8:]))
		if c.sizes == 0 || c.sizes > 1<<24 {
			return false
		}
		if fixed > 0 {
			c.required = c.sizes * fixed
			return n == 12
		}
		if n != 12+int64(c.sizes)*4 {
			return false
		}
		var block [16384]byte
		for offset := start + 12; offset < end; {
			part := block[:min(int64(len(block)), end-offset)]
			if _, err := r.ReadAt(part, offset); err != nil {
				return false
			}
			offset += int64(len(part))
			for len(part) > 0 {
				size := uint64(be.Uint32(part))
				if size == 0 {
					return false
				}
				c.required += size
				part = part[4:]
			}
		}
	case "mdat":
		c.payload += uint64(n)
	case "moof", "mvex":
		return false
	}
	return true
}
func (c *mp4Clock) millis() int64 {
	if !c.audio || c.packets != c.sizes || c.ticks != c.duration || c.required == 0 || c.required > c.payload {
		return 0
	}
	return millis(c.ticks, c.rate)
}

func waveMillis(r io.ReaderAt, size int64) int64 {
	var b [24]byte
	if _, err := r.ReadAt(b[:12], 0); err != nil || int64(le.Uint32(b[4:]))+8 != size {
		return 0
	}
	var rate, align, data uint64
	off := int64(12)
	for count := 0; count < 1024 && off+8 <= size; count++ {
		if _, err := r.ReadAt(b[:8], off); err != nil {
			return 0
		}
		n := int64(le.Uint32(b[4:]))
		off += 8
		if off+n > size {
			return 0
		}
		switch string(b[:4]) {
		case "fmt ":
			if _, err := r.ReadAt(b[:16], off); err != nil || n < 16 || rate != 0 || le.Uint16(b[:]) != 1 {
				return 0
			}
			rate = uint64(le.Uint32(b[4:]))
			align = uint64(le.Uint16(b[12:]))
			bits := uint64(le.Uint16(b[14:]))
			if align == 0 || bits%8 != 0 || align != uint64(le.Uint16(b[2:]))*bits/8 || rate*align != uint64(le.Uint32(b[8:])) {
				return 0
			}
		case "data":
			if data != 0 || n == 0 {
				return 0
			}
			data = uint64(n)
		}
		off += n + (n & 1)
	}
	if off != size || align == 0 || data%align != 0 {
		return 0
	}
	return millis(data/align, rate)
}

func flacMillis(r io.ReaderAt, size int64) int64 {
	var b [26]byte
	if _, err := r.ReadAt(b[:], 0); err != nil {
		return 0
	}
	info := be.Uint64(b[18:26])
	off := int64(4)
	for i := 0; i < 64; i++ {
		if _, err := r.ReadAt(b[:4], off); err != nil {
			return 0
		}
		off += 4 + int64(be.Uint32(b[:4])&0xffffff)
		if off+6 > size {
			return 0
		}
		if b[0]&128 != 0 {
			if _, err := r.ReadAt(b[:2], off); err != nil || b[0] != 0xff || b[1]&0xfe != 0xf8 {
				return 0
			}
			return millis(info&((1<<36)-1), info>>44)
		}
	}
	return 0
}
