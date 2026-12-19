package main

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"io"
)

// This lab generates two different low-level triangle tones with integer arithmetic.
// The WAV is seekable by construction. Neither credentials nor audio need a staging directory.
const rate = 44100
const blockSize = 256 * 1024

type wave struct {
	header [44]byte
	size   int64
}

func newWave(seconds int) wave {
	var w wave
	n := uint32(rate * 4 * seconds)
	h := w.header[:]
	copy(h[:], "RIFF")
	binary.LittleEndian.PutUint32(h[4:], n+36)
	copy(h[8:], "WAVEfmt ")
	le := binary.LittleEndian
	le.PutUint32(h[16:], 16)
	le.PutUint16(h[20:], 1)
	le.PutUint16(h[22:], 2)
	le.PutUint32(h[24:], rate)
	le.PutUint32(h[28:], rate*4)
	le.PutUint16(h[32:], 4)
	le.PutUint16(h[34:], 16)
	copy(h[36:], "data")
	le.PutUint32(h[40:], n)
	w.size = int64(n) + 44
	return w
}

func channel(frame int64, half int64) uint16 {
	v := frame%(half*2) - half
	if v < 0 {
		v = -v
	}
	return uint16((2*v - half) * 48)
}

// ReadAt also handles ranges that start inside the header or inside a sample frame.
func (w wave) ReadAt(p []byte, off int64) (int, error) {
	if off < 0 || off >= w.size {
		return 0, io.EOF
	}
	var err error
	if int64(len(p)) > w.size-off {
		p = p[:w.size-off]
		err = io.EOF
	}
	n := len(p)
	if off < 44 {
		m := copy(p, w.header[off:])
		off += int64(m)
		p = p[m:]
	}
	offset := off - 44
	for len(p) > 0 {
		frame := offset / 4
		var sample [4]byte
		binary.LittleEndian.PutUint16(sample[:], channel(frame, 50))
		binary.LittleEndian.PutUint16(sample[2:], channel(frame, 35))
		part := copy(p, sample[offset%4:])
		offset += int64(part)
		p = p[part:]
	}
	return n, err
}

func (w wave) digest() string {
	h := sha256.New()
	_, err := io.Copy(h, io.NewSectionReader(w, 0, w.size))
	if err != nil {
		panic(err)
	} // memory-only, fixed lengths
	return hex.EncodeToString(h.Sum(nil))
}
