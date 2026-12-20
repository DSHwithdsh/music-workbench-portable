package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"strings"
	"unicode"
	"unicode/utf8"
)

// Windows and macOS 0.4.1 write this subset of Pipeline.report_snapshot
// after conversion, tagging and archiving. Only verified end products count.
// Do not read staging paths, diagnostics, settings, accounts or raw results.
type downloadReport struct {
	Downloads []struct {
		URL      string `json:"url"`
		Status   string `json:"status"`
		Verified []struct {
			Path   string `json:"path"`
			Digest string `json:"sha256"`
		} `json:"verified"`
	} `json:"downloads"`
}

const reportLimit = 16 << 20

func readReport(path string) (downloadReport, error) {
	var report downloadReport
	bad := errors.New("无法读取工作台任务报告，请选取 logs 下的单份 JSON 文件")
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > reportLimit {
		return report, bad
	}
	f, err := os.Open(path)
	if err != nil {
		return report, bad
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, reportLimit+1))
	after, statErr := f.Stat()
	if err != nil || statErr != nil || !sameFile(info, after) || int64(len(data)) != info.Size() ||
		!utf8.Valid(data) || json.Unmarshal(bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf}), &report) != nil ||
		report.Downloads == nil || len(report.Downloads) > maxEntries {
		return downloadReport{}, bad
	}
	return report, nil
}

// Parse as text, never as a path on the receiving OS. Compare components
// before stripping the explicitly named old root. Do not clean "..", infer
// basenames, follow UNC paths, or look up anything on the old machine.
func sourcePath(s string) (parts []string, windows bool, ok bool) {
	if len(s) < 2 || len(s) > 4096 || strings.IndexFunc(s, unicode.IsControl) >= 0 || !utf8.ValidString(s) {
		return nil, false, false
	}
	windows = len(s) >= 3 && ((s[0] >= 'A' && s[0] <= 'Z') || (s[0] >= 'a' && s[0] <= 'z')) && s[1] == ':' && (s[2] == '\\' || s[2] == '/')
	if windows {
		s = strings.ReplaceAll(s, `\`, "/")
	} else if s[0] != '/' || strings.HasPrefix(s, "//") {
		return nil, false, false
	}
	parts = strings.Split(strings.TrimSuffix(s, "/"), "/")
	if len(parts) < 2 {
		return nil, false, false
	}
	for _, p := range parts[1:] {
		if p == "" || p == "." || p == ".." || strings.ContainsAny(p, `:\`) ||
			windows && (strings.HasSuffix(p, ".") || strings.HasSuffix(p, " ")) {
			return nil, false, false
		}
	}
	return parts, windows, true
}

func mappedFile(root []string, windows bool, raw string) (string, bool) {
	parts, win, ok := sourcePath(raw)
	if !ok || win != windows || len(parts) <= len(root) || strings.HasSuffix(raw, "/") || strings.HasSuffix(raw, `\`) {
		return "", false
	}
	for i, p := range root {
		if p != parts[i] && (!windows || !strings.EqualFold(p, parts[i])) {
			return "", false
		}
	}
	rel := strings.Join(parts[len(root):], "/")
	return rel, safeRelative(rel)
}

// Match download_item in the release clients. A collection ID alone says
// nothing about an individual recording. Do not derive IDs from filenames.
func reportReference(raw string) (metadata, bool) {
	if len(raw) > 4096 {
		return metadata{}, false
	}
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "https" || !strings.EqualFold(u.Host, "music.apple.com") || u.User != nil ||
		strings.ContainsAny(u.Path, `\`) || strings.Contains(strings.ToLower(u.EscapedPath()), "%2f") {
		return metadata{}, false
	}
	path := strings.TrimSuffix(strings.TrimPrefix(u.Path, "/"), "/")
	parts := strings.Split(path, "/")
	if len(parts) < 3 || len(parts) > 4 || !region.MatchString(strings.ToLower(parts[0])) {
		return metadata{}, false
	}
	for _, s := range parts {
		if s == "" || s == "." || s == ".." {
			return metadata{}, false
		}
	}
	params, err := url.ParseQuery(u.RawQuery)
	if err != nil || len(params["i"]) > 1 {
		return metadata{}, false
	}
	m := metadata{Country: strings.ToLower(parts[0])}
	id := parts[len(parts)-1]
	if song, found := params["i"]; found {
		if !decimal.MatchString(song[0]) {
			return metadata{}, false
		}
		m.SongID = song[0]
	}
	switch parts[1] {
	case "album":
		if !decimal.MatchString(id) {
			return metadata{}, false
		}
		m.AlbumID = id
	case "song":
		if !decimal.MatchString(id) || (m.SongID != "" && m.SongID != id) {
			return metadata{}, false
		}
		m.SongID = id
	case "playlist":
		if !playlistID.MatchString(id) {
			return metadata{}, false
		}
		m.Playlist = id
	default:
		return metadata{}, false
	}
	return m, true
}

// Keep an embedded track ID if the original download was an album or list.
// Never attach a different song's identity to an already numbered file.
func attachReference(a *asset, m metadata) bool {
	for _, pair := range [][2]string{{a.SongID, m.SongID}, {a.AlbumID, m.AlbumID}, {a.Playlist, m.Playlist}, {a.Country, m.Country}} {
		if pair[0] != "" && pair[1] != "" && pair[0] != pair[1] {
			return false
		}
	}
	textIfEmpty(&a.SongID, m.SongID)
	textIfEmpty(&a.AlbumID, m.AlbumID)
	textIfEmpty(&a.Playlist, m.Playlist)
	textIfEmpty(&a.Country, m.Country)
	return true
}

func (lib *library) readReports(paths []string, original string) error {
	if original == "" {
		original = lib.path
	}
	base, windows, ok := sourcePath(original)
	if !ok {
		return errors.New("请用 --report-root 指定原输出文件夹的完整路径，不能指定整个磁盘")
	}
	seen := make(map[string]*asset)
	count := 0
	for i, path := range paths {
		report, err := readReport(path)
		if err != nil {
			return fmt.Errorf("第 %d 份报告无效，%w", i+1, err)
		}
		for _, record := range report.Downloads {
			id, valid := reportReference(record.URL)
			if !valid || record.Status != "完成" && record.Status != "已跳过" || len(record.Verified) == 0 {
				lib.ignored++
				continue
			}
			count += len(record.Verified)
			if count > maxEntries {
				return errors.New("任务报告合计最多 10000 个成品记录")
			}
			for _, p := range record.Verified {
				rel, ok := mappedFile(base, windows, p.Path)
				if !ok || !digestPattern.MatchString(p.Digest) {
					lib.ignored++
					continue
				}
				if previous := seen[rel]; previous != nil {
					if previous.digest == p.Digest {
						attachReference(previous, id)
					}
					lib.ignored++
					continue
				}
				if err := lib.localChecked(rel, metadata{}, p.Digest, &id); err != nil {
					lib.ignored++
					continue
				}
				seen[rel] = lib.tracks[len(lib.tracks)-1]
			}
		}
	}
	if len(seen) == 0 {
		return errors.New("没有与报告吻合的成品，请核对原输出根目录、相对位置和文件校验值。未改为扫描整个目录")
	}
	return nil
}

// Local handoffs need only relative paths, hashes and references. A remote
// listing also needs the metadata and size before the first file request.
func (lib *library) writeCatalog(name string, remote bool) error {
	out := manifest{Version: 1}
	for _, a := range lib.tracks {
		if a.digest == "" || !safeRelative(a.relative) {
			return errors.New("仅可导出已校验的本地成品")
		}
		if remote {
			if !safeObject(a.relative) {
				return errors.New("文件名含有容易混淆的网址转义，无法生成 HTTPS 对象名称")
			}
			out.Items = append(out.Items, manifestItem{
				metadata: a.metadata, Object: a.relative, SHA256: a.digest, Export: true,
			})
			continue
		}
		out.Items = append(out.Items, manifestItem{
			metadata: metadata{SongID: a.SongID, AlbumID: a.AlbumID, ArtistID: a.ArtistID,
				Playlist: a.Playlist, Country: a.Country, DurationMS: a.DurationMS},
			Path: a.relative, SHA256: a.digest, Export: true,
		})
	}
	data, err := json.Marshal(out)
	if err != nil || len(data)+1 > 12<<20 {
		return errors.New("清单过大，请减少所选报告")
	}
	f, err := os.OpenFile(name, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return errors.New("无法新建清单，请选择新的文件名")
	}
	_, err = f.Write(append(data, '\n'))
	if err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err != nil || closeErr != nil {
		os.Remove(name)
		return errors.New("未能保存成品清单")
	}
	return nil
}
