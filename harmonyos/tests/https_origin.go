// Usage: go run tests/https_origin.go NEW_TEMP_DIRECTORY
// With --full-track, pipe in the synthetic ALAC from full_track.py.
// Loopback-only HTTPS source for the AMDL companion integration test.
// No file browsing or outgoing requests.
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"time"
)

func tone(seconds int) []byte {
	const rate = 44100
	frames := seconds * rate
	b := make([]byte, 44+4*frames)
	put := func(i, n int) { binary.LittleEndian.PutUint32(b[i:], uint32(n)) }
	copy(b, "RIFF")
	put(4, len(b)-8)
	copy(b[8:], "WAVEfmt ")
	put(16, 16)
	b[20], b[22], b[32], b[34] = 1, 2, 4, 16
	put(24, rate)
	put(28, rate*4)
	copy(b[36:], "data")
	put(40, len(b)-44)
	for i := 0; i < frames; i++ {
		for ch := 0; ch < 2; ch++ {
			y := math.Sin(float64(i) * 2 * math.Pi * float64(330+ch*110) / rate)
			binary.LittleEndian.PutUint16(b[44+i*4+ch*2:], uint16(int16(y*1200)))
		}
	}
	return b
}

func main() {
	anonymous := len(os.Args) == 3 && os.Args[2] == "--anonymous-loopback"
	full := len(os.Args) == 3 && os.Args[2] == "--full-track"
	if (!full && !anonymous && len(os.Args) != 2) || os.Mkdir(os.Args[1], 0700) != nil {
		panic("choose a new temporary folder")
	}
	save := func(name string, b []byte) {
		if err := os.WriteFile(filepath.Join(os.Args[1], name), b, 0600); err != nil {
			panic("cannot save test data")
		}
	}
	secret := rand.Text()
	save("access", []byte(secret))
	const prefix = "/music/"
	list := []string{"跨段续传 #1 & 100%.wav", "内容不符.wav", "已移走.wav", "不可用.wav", "完整音频.wav"}
	var long, short []byte
	offset := 524288
	if full {
		data, err := io.ReadAll(io.LimitReader(os.Stdin, 16<<20))
		if err != nil || len(data) < 9<<20 || len(data) == 16<<20 || string(data[4:8]) != "ftyp" ||
			!bytes.Contains(data, []byte("落日回旋")) || !bytes.Contains(data, []byte("合成音源")) {
			panic("pipe the 192-second synthetic ALAC from full_track.py")
		}
		long, list[0], offset = data, "落日回旋 #1 & 100%.m4a", 16*262144
	} else {
		long, short = tone(40), tone(4)
	}
	var interrupted atomic.Bool
	var fullStarts atomic.Int32
	var publicCatalog atomic.Pointer[[]byte]
	handler := func(w http.ResponseWriter, r *http.Request) {
		auth := r.Header.Get("Authorization")
		if r.Method != "GET" || (!anonymous || auth != "") && auth != "Bearer "+secret || !strings.HasPrefix(r.URL.Path, prefix) {
			if r.Method == "GET" && r.URL.Path == prefix+"catalog.json" && auth == "" && !anonymous {
				fmt.Println("FIXTURE no delivery without file service access")
			}
			w.WriteHeader(401)
			return
		}
		name := strings.TrimPrefix(r.URL.Path, prefix)
		if name == "catalog.json" {
			doc := publicCatalog.Load()
			if doc == nil {
				w.WriteHeader(503)
				return
			}
			fmt.Println("FIXTURE served synthetic catalog")
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write(*doc)
			return
		}
		if full && name != list[0] {
			w.WriteHeader(404)
			return
		}
		block := r.Header.Get("Range")
		if !strings.HasPrefix(block, "bytes=") {
			w.WriteHeader(400)
			return
		}
		body := short
		switch name {
		case list[0]:
			body = long
			if block != "bytes=0-0" {
				if strings.HasPrefix(block, "bytes=0-") {
					fmt.Printf("FIXTURE full starts %d\n", fullStarts.Add(1))
				}
				if strings.HasPrefix(block, fmt.Sprintf("bytes=%d-", offset)) {
					if !interrupted.Swap(true) {
						fmt.Printf("FIXTURE one 503 at %d\n", offset)
						w.WriteHeader(503)
						return
					}
					fmt.Printf("FIXTURE resumed at %d\n", offset)
				}
				if full {
					fmt.Printf("FIXTURE range %s\n", block)
				}
				time.Sleep(160 * time.Millisecond)
			}
		case list[1], list[4]:
		case list[2]:
			w.WriteHeader(404)
			return
		case list[3]:
			w.WriteHeader(403)
			return
		default:
			w.WriteHeader(404)
			return
		}
		http.ServeContent(w, r, name, time.Time{}, bytes.NewReader(body))
	}
	server := httptest.NewTLSServer(http.HandlerFunc(handler))
	defer server.Close()
	save("test.pem", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: server.Certificate().Raw}))
	pin := sha256.Sum256(server.Certificate().RawSubjectPublicKeyInfo)
	save("pin", []byte(base64.StdEncoding.EncodeToString(pin[:])))
	save("address", []byte(server.URL+prefix))
	var items []map[string]any
	for i, name := range list {
		if full {
			items = append(items, map[string]any{
				"object": name, "format": "ALAC", "title": "落日回旋", "artist": "合成音源", "album": "整曲测试",
				"track": 1, "disc": 1, "country": "cn", "adamId": "9000000000000000312", "collectionId": "9200000000000000312",
				"allowExport": true, "bytes": len(long), "sha256": fmt.Sprintf("%x", sha256.Sum256(long)),
				"sampleRate": 44100, "bitDepth": 16, "durationMs": 192000,
			})
			break
		}
		data := short
		if i == 0 {
			data = long
		}
		sum := fmt.Sprintf("%x", sha256.Sum256(data))
		if i == 1 {
			sum = strings.Repeat("0", 64)
		}
		items = append(items, map[string]any{
			"object": name, "format": "WAV", "title": strings.TrimSuffix(name, ".wav"),
			"artist": "合成音源", "album": "分段验证", "track": i + 1, "disc": 1, "country": "cn",
			"collectionId": "9200000000000000009", "adamId": fmt.Sprint(930000000000000001 + i),
			"allowExport": true, "bytes": len(data), "sha256": sum, "sampleRate": 44100, "bitDepth": 16,
		})
	}
	manifest, e := json.Marshal(map[string]any{"version": 1, "items": items})
	if e != nil {
		panic(e)
	}
	save("catalog.json", manifest)
	publicCatalog.Store(&manifest)
	if full {
		fmt.Printf("FIXTURE 192s %d bytes SHA256 %x\n", len(long), sha256.Sum256(long))
	} else {
		fmt.Printf("FIXTURE 40s %d bytes SHA256 %x\n", len(long), sha256.Sum256(long))
		fmt.Printf("FIXTURE 4s %d bytes SHA256 %x\n", len(short), sha256.Sum256(short))
	}
	save("ready", []byte("ready"))
	// Suitable for a disposable guest. No certificates are installed in the OS.
	time.Sleep(2 * time.Hour)
}
