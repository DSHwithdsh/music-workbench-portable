// The companion publishes only the owner's explicitly selected exports.
// Addresses, filesystem paths and account information never occur on the wire.
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"unicode"
	"unicode/utf8"
)

const (
	maxEntries       = 10000
	maxBytes   int64 = 8 << 30
	pageLimit        = 50
	chunk            = 256 * 1024
)

var (
	decimal       = regexp.MustCompile("^[0-9]{1,20}$")
	region        = regexp.MustCompile("^[a-z]{2}$")
	playlistID    = regexp.MustCompile("^pl\\.[A-Za-z0-9-]{1,100}$")
	idPattern     = regexp.MustCompile("^[0-9a-f]{32}$")
	digestPattern = regexp.MustCompile("^[0-9a-f]{64}$")
	allowedFormat = map[string]bool{"WAV": true, "FLAC": true, "ALAC": true, "AAC": true, "MP3": true}
)

type metadata struct {
	Title       string `json:"title"`
	Artist      string `json:"artist"`
	Album       string `json:"album"`
	AlbumArtist string `json:"albumArtist,omitempty"`
	SongID      string `json:"adamId"`
	AlbumID     string `json:"collectionId"`
	ArtistID    string `json:"artistId"`
	Playlist    string `json:"playlistId"`
	Country     string `json:"country"`
	Track       int    `json:"track"`
	Disc        int    `json:"disc"`
	Format      string `json:"format"`
	Rate        int    `json:"sampleRate"`
	Bits        int    `json:"bitDepth"`
	Size        int64  `json:"bytes"`
	DurationMS  int64  `json:"durationMs,omitempty"` // Expected song length, independent of the offered file.
}
type listing struct {
	metadata
	Key string `json:"asset_id"`
}
type asset struct {
	listing
	// Private information. Only listing can be serialized in catalogue results.
	position int
	relative string
	info     os.FileInfo
	remote   string
	digest   string
}
type library struct {
	collections map[string]catalogCollection
	root        *os.Root
	path        string
	upstream    *origin
	tracks      []*asset
	index       map[string]*asset
	ignored     int
	unavailable int
}
type requestFilter struct {
	Term       string `json:"term"`
	Kind       string `json:"kind"`
	References []ref  `json:"links"`
	Format     string `json:"format"`
	Offset     int    `json:"offset"`
}
type ref struct {
	Kind    string `json:"kind"`
	Country string `json:"country"`
	ID      string `json:"id"`
}
type page struct {
	Items     []listing `json:"items"`
	Total     int       `json:"total"`
	Offset    int       `json:"offset"`
	Unmatched int       `json:"unmatched"`
}

func (q requestFilter) valid() bool {
	if len(q.References) > 50 || len(q.Term) > 640 || q.Offset < 0 || q.Offset > maxEntries ||
		(len(q.References) > 0 && q.Term != "") || (q.Format != "" && !allowedFormat[q.Format]) {
		return false
	}
	switch q.Kind {
	case "", "song", "album", "artist":
	default:
		return false
	}
	for _, r := range q.References {
		if !region.MatchString(r.Country) {
			return false
		}
		switch r.Kind {
		case "song", "artist", "album":
			if !decimal.MatchString(r.ID) {
				return false
			}
		case "playlist":
			if !playlistID.MatchString(r.ID) {
				return false
			}
		default:
			return false
		}
	}
	return true
}

func (m metadata) match(r ref) bool {
	if m.Country != "" && m.Country != r.Country {
		return false
	}
	switch r.Kind {
	case "song":
		return m.SongID == r.ID
	case "artist":
		return m.ArtistID == r.ID
	case "album":
		return m.AlbumID == r.ID
	case "playlist":
		return m.Playlist == r.ID
	}
	return false
}

func (lib *library) search(q requestFilter) page {
	result := page{Offset: q.Offset, Items: []listing{}}
	words := strings.Fields(strings.ToLower(q.Term))
	found := make([]bool, len(q.References))
	for _, t := range lib.order(q.References) {
		if q.Format != "" && q.Format != t.Format {
			continue
		}
		matched := len(found) == 0
		for i, r := range q.References {
			if lib.match(t, r) {
				found[i] = true
				matched = true
			}
		}
		if !matched {
			continue
		}
		text := t.Title + " " + t.Artist + " " + t.Album + " " + t.AlbumArtist
		switch q.Kind {
		case "song":
			text = t.Title
		case "artist":
			text = t.Artist + " " + t.AlbumArtist
		case "album":
			text = t.Album
		}
		text = strings.ToLower(text)
		for _, w := range words {
			if !strings.Contains(text, w) {
				matched = false
				break
			}
		}
		if !matched {
			continue
		}
		if result.Total >= q.Offset && len(result.Items) < pageLimit {
			view := t.listing
			for _, r := range q.References {
				if r.Kind == "playlist" && lib.match(t, r) {
					view.Playlist = r.ID
					break
				}
			}
			result.Items = append(result.Items, view)
		}
		result.Total++
	}
	for _, ok := range found {
		if !ok {
			result.Unmatched++
		}
	}
	return result
}

func clean(s string) string {
	s = strings.Map(func(c rune) rune {
		if unicode.IsControl(c) || unicode.Is(unicode.Cf, c) {
			return -1
		}
		return c
	}, s)
	s = strings.TrimSpace(s)
	if utf8.RuneCountInString(s) > 180 {
		s = string([]rune(s)[:180])
	}
	return s
}

func (lib *library) add(a *asset) error {
	a.Title = clean(a.Title)
	a.Artist = clean(a.Artist)
	a.Album = clean(a.Album)
	a.AlbumArtist = clean(a.AlbumArtist)
	if len(lib.tracks) >= maxEntries || a.Title == "" || !allowedFormat[a.Format] ||
		a.Size < 44 || a.Size > maxBytes || a.Disc < 0 || a.Disc > 9999 || a.Track < 0 || a.Track > 99999 ||
		a.Rate < 0 || a.Rate > 768000 || a.Bits < 0 || a.Bits > 64 || !validDuration(a.DurationMS) ||
		(a.Country != "" && !region.MatchString(a.Country)) ||
		(a.Playlist != "" && !playlistID.MatchString(a.Playlist)) {
		return errors.New("音频信息或条目数量无效")
	}
	for _, id := range []string{a.SongID, a.AlbumID, a.ArtistID} {
		if id != "" && !decimal.MatchString(id) {
			return errors.New("资源编号无效")
		}
	}
	a.Key = randomHex(16)
	lib.tracks = append(lib.tracks, a)
	lib.index[a.Key] = a
	return nil
}

func safeRelative(path string) bool {
	if !fs.ValidPath(path) || path == "." || strings.ContainsAny(path, "\\:\x00") || len(path) > 4096 {
		return false
	}
	for _, part := range strings.Split(path, "/") {
		if strings.HasPrefix(part, ".") || strings.EqualFold(part, "tag-backups") {
			return false
		}
	}
	return true
}

func (lib *library) file(path string) (*os.File, os.FileInfo, error) {
	if lib.root == nil || !safeRelative(path) {
		return nil, nil, errors.New("非法导出位置")
	}
	// Root confines all traversal even when directories change concurrently.
	current := ""
	for _, name := range strings.Split(path, "/") {
		if current != "" {
			current += "/"
		}
		current += name
		st, e := lib.root.Lstat(current)
		if e != nil || st.Mode()&os.ModeSymlink != 0 || (current != path && !st.IsDir()) {
			return nil, nil, errors.New("导出目录已变化")
		}
	}
	info, e := lib.root.Lstat(path)
	if e != nil || !info.Mode().IsRegular() || info.Size() < 44 || info.Size() > maxBytes {
		return nil, nil, errors.New("导出文件无效")
	}
	f, e := lib.root.Open(path)
	if e != nil {
		return nil, nil, e
	}
	after, e := f.Stat()
	if e != nil || !sameFile(info, after) {
		f.Close()
		return nil, nil, errors.New("导出文件已变化")
	}
	return f, after, nil
}
func sameFile(a, b os.FileInfo) bool {
	return a != nil && b != nil && b.Mode().IsRegular() && os.SameFile(a, b) && a.Size() == b.Size() && a.ModTime() == b.ModTime()
}
func (lib *library) local(rel string, m metadata) error {
	return lib.localChecked(rel, m, "", nil)
}

// A report or manifest digest is a requirement, not a substitute for checking
// the bytes now and again when a task starts.
func (lib *library) localChecked(rel string, m metadata, digest string, reference *metadata) error {
	if digest != "" && !digestPattern.MatchString(digest) {
		return errors.New("无效的成品校验值")
	}
	if filepath.IsAbs(rel) {
		var err error
		rel, err = filepath.Rel(lib.path, rel)
		if err != nil {
			return err
		}
	}
	rel = filepath.ToSlash(rel)
	f, info, e := lib.file(rel)
	if e != nil {
		return e
	}
	defer f.Close()
	expected := m.Format
	m.Format = ""
	if err := readTags(f, info.Size(), rel, &m); err != nil {
		return err
	}
	if expected != "" && expected != m.Format {
		return errors.New("声明格式与源音频不同")
	}
	if m.Title == "" {
		base := filepath.Base(rel)
		m.Title = strings.TrimSuffix(base, filepath.Ext(base))
	}
	// A folder in a relocated receipt may be a private task name, not an album.
	if m.Album == "" && digest == "" && filepath.Dir(rel) != "." {
		m.Album = filepath.Base(filepath.Dir(rel))
	}
	m.Size = info.Size()
	if digest != "" {
		h := sha256.New()
		n, readErr := io.Copy(h, io.NewSectionReader(f, 0, m.Size))
		now, statErr := f.Stat()
		if readErr != nil || statErr != nil || !sameFile(info, now) || n != m.Size || hex.EncodeToString(h.Sum(nil)) != digest {
			return errors.New("成品与原记录不一致")
		}
	}
	a := &asset{listing: listing{metadata: m}, relative: rel, info: info, digest: digest}
	if reference != nil && !attachReference(a, *reference) {
		return errors.New("报告编号与现有音频标签不符")
	}
	return lib.add(a)
}
func (lib *library) scan() error {
	if lib.root == nil {
		return errors.New("请选择拥有导出权的曲目目录")
	}
	return fs.WalkDir(lib.root.FS(), ".", func(name string, item fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if name == "." {
			return nil
		}
		if !safeRelative(name) {
			if item.IsDir() {
				return fs.SkipDir
			}
			return nil
		}
		if !item.Type().IsRegular() {
			return nil
		}
		switch strings.ToLower(filepath.Ext(name)) {
		case ".flac", ".wav", ".m4a", ".mp3":
		default:
			return nil
		}
		if len(lib.tracks) >= maxEntries {
			return errors.New("最多 10000 份授权音频")
		}
		if err := lib.local(name, metadata{}); err != nil {
			lib.ignored++
		}
		return nil
	})
}

// The pinned macOS legacy provider emits AMDL_ARTIFACT:: followed by a
// version-1 record. Pick a small allowlist of fields. In particular no raw
// metadata, lyrics, cover, remote credentials or absolute path goes to a client.
type amItem struct {
	ID         string `json:"id"`
	Attributes struct {
		Name        string `json:"name"`
		Artist      string `json:"artistName"`
		Album       string `json:"albumName"`
		AlbumArtist string `json:"albumArtistName"`
		Disc        int    `json:"discNumber"`
		Track       int    `json:"trackNumber"`
		DurationMS  int64  `json:"durationInMillis"`
	} `json:"attributes"`
	Relationships struct {
		Artists struct {
			Data []struct {
				ID string `json:"id"`
			} `json:"data"`
		} `json:"artists"`
		Albums struct {
			Data []struct {
				ID string `json:"id"`
			} `json:"data"`
		} `json:"albums"`
	} `json:"relationships"`
}
type event struct {
	Version  int    `json:"version"`
	Path     string `json:"path"`
	Track    amItem `json:"track"`
	Album    amItem `json:"album"`
	Playlist amItem `json:"playlist"`
	Position int    `json:"position"`
}

func validDuration(ms int64) bool {
	// Zero means absent. Values in JSON must be exact integers on the ArkTS side.
	return ms >= 0 && ms <= (1<<53)-1
}

func (lib *library) events(in io.Reader) error {
	lines := bufio.NewScanner(in)
	lines.Buffer(make([]byte, 65536), 16<<20)
	for lines.Scan() {
		raw := bytes.TrimSpace(lines.Bytes())
		prefix := []byte("AMDL_ARTIFACT::")
		if !bytes.HasPrefix(raw, prefix) {
			continue
		}
		var ev event
		if json.Unmarshal(raw[len(prefix):], &ev) != nil || ev.Version != 1 || !decimal.MatchString(ev.Track.ID) {
			return errors.New("不识别的 AMDL 成品记录")
		}
		a := ev.Track.Attributes
		m := metadata{SongID: ev.Track.ID, Title: a.Name, Artist: a.Artist, Album: a.Album, Track: a.Track, Disc: a.Disc, AlbumID: ev.Album.ID, Playlist: ev.Playlist.ID}
		m.AlbumArtist = a.AlbumArtist
		m.DurationMS = a.DurationMS
		if m.AlbumArtist == "" && ev.Album.ID != "" {
			m.AlbumArtist = ev.Album.Attributes.Artist
		}
		if m.Album == "" {
			m.Album = ev.Album.Attributes.Name
		}
		if m.Track == 0 {
			m.Track = ev.Position
		}
		if d := ev.Track.Relationships.Artists.Data; len(d) > 0 {
			m.ArtistID = d[0].ID
		}
		if d := ev.Track.Relationships.Albums.Data; len(d) > 0 && m.AlbumID == "" {
			m.AlbumID = d[0].ID
		}
		if err := lib.local(ev.Path, m); err != nil {
			return errors.New("AMDL 成品已移动、超出指定目录或文件不受支持")
		}
		if ev.Position > 0 && ev.Position <= maxEntries {
			lib.tracks[len(lib.tracks)-1].position = ev.Position
		}
	}
	return lines.Err()
}

type manifestItem struct {
	metadata
	Path   string `json:"path"`
	Object string `json:"object"`
	SHA256 string `json:"sha256"`
	Export bool   `json:"allowExport"`
}
type manifest struct {
	Version int            `json:"version"`
	Items   []manifestItem `json:"items"`
}

func (lib *library) load(in io.Reader) error {
	data, e := io.ReadAll(io.LimitReader(in, (12<<20)+1))
	if e != nil || len(data) > 12<<20 {
		return errors.New("清单过大或无法读取")
	}
	var list manifest
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if dec.Decode(&list) != nil || dec.Decode(new(any)) != io.EOF || list.Version != 1 || len(list.Items) > maxEntries {
		return errors.New("仅支持第 1 版授权清单")
	}
	for i, row := range list.Items {
		if !row.Export {
			lib.ignored++
			continue
		}
		var e error
		switch {
		case row.Object != "" && row.Path == "" && lib.upstream != nil && safeObject(row.Object) && digestPattern.MatchString(row.SHA256):
			e = lib.add(&asset{listing: listing{metadata: row.metadata}, remote: row.Object, digest: row.SHA256})
		case row.Path != "" && row.Object == "":
			e = lib.localChecked(row.Path, row.metadata, row.SHA256, nil)
		default:
			e = errors.New("需要一个明确的授权来源")
		}
		if e != nil {
			return fmt.Errorf("授权清单第 %d 项无效", i+1)
		}
	}
	return nil
}
func (lib *library) sort() {
	sort.SliceStable(lib.tracks, func(i, j int) bool {
		a, b := lib.tracks[i], lib.tracks[j]
		if a.Album != b.Album {
			return a.Album < b.Album
		}
		if a.Disc != b.Disc {
			return a.Disc < b.Disc
		}
		if a.Track != b.Track {
			return a.Track < b.Track
		}
		return a.Title < b.Title
	})
}
