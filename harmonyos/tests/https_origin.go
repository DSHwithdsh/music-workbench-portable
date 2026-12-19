// Usage: go run tests/https_origin.go NEW_TEMP_DIRECTORY
// Loopback-only HTTPS source for the AMDL companion integration test.
// All music is generated in memory. Never reads user files or sends requests.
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
	if (!anonymous && len(os.Args) != 2) || os.Mkdir(os.Args[1], 0700) != nil {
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
	long, short := tone(40), tone(4)
	var interrupted atomic.Bool
	var fullStarts atomic.Int32
	handler := func(w http.ResponseWriter, r *http.Request) {
		auth := r.Header.Get("Authorization")
		if r.Method != "GET" || (!anonymous || auth != "") && auth != "Bearer "+secret || !strings.HasPrefix(r.URL.Path, prefix) {
			w.WriteHeader(401)
			return
		}
		name := strings.TrimPrefix(r.URL.Path, prefix)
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
				if strings.HasPrefix(block, "bytes=524288-") {
					if !interrupted.Swap(true) {
						fmt.Println("FIXTURE one 503 at 524288")
						w.WriteHeader(503)
						return
					}
					fmt.Println("FIXTURE resumed at 524288")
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
	fmt.Printf("FIXTURE 40s %d bytes SHA256 %x\n", len(long), sha256.Sum256(long))
	fmt.Printf("FIXTURE 4s %d bytes SHA256 %x\n", len(short), sha256.Sum256(short))
	save("ready", []byte("ready"))
	// Suitable for a disposable guest. No certificates are installed in the OS.
	time.Sleep(2 * time.Hour)
}
