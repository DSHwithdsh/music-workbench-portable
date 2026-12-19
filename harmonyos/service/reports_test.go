package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestReportRoots(t *testing.T) {
	for _, v := range []struct{ root, file, result string }{
		{`D:\外置盘\输出`, `d:/外置盘/输出/夜曲 #1 & 100%.wav`, "夜曲 #1 & 100%.wav"},
		{`D:\MUSIC\`, `d:\Music\艺人\专辑\歌.m4a`, "艺人/专辑/歌.m4a"},
		{"/Volumes/音乐/", "/Volumes/音乐/歌/1.flac", "歌/1.flac"},
		{"/Volumes/音乐", "/Volumes/音乐-copy/1.flac", ""},
		{"/Volumes/Music", "/Volumes/music/1.flac", ""},
		{"/share", "/share/../share/f.wav", ""},
		{"/share", "/share/.staging/f.wav", ""},
		{"/share", "/share/tag-backups/f.wav", ""},
		{"/share", "/share//other/f.wav", ""},
		{"/share", "/share/./file.wav", ""},
		{"/share", "file:///share/file.wav", ""},
		{`D:\Music`, `D:\Music\out\..\test.wav`, ""},
		{`D:\Music`, `D:\Music\file.wav:other`, ""},
		{`D:\Music`, `D:\MusicMore\file.wav`, ""},
		{`D:\Music`, `E:\Music\file.wav`, ""},
		{`D:\Music`, `\\host\Music\file.wav`, ""},
	} {
		base, win, ok := sourcePath(v.root)
		rel, valid := mappedFile(base, win, v.file)
		if !ok || valid != (v.result != "") || rel != v.result && valid {
			t.Errorf("bad mapping %q %q: %q %v", v.root, v.file, rel, valid)
		}
	}
	for _, v := range []string{"", "/", "/..", "/tmp/../test", `D:\`, `D:music`, `\\server\share`, "/a/\x00n"} {
		if _, _, ok := sourcePath(v); ok {
			t.Errorf("accepted %q", v)
		}
	}
}

func TestReportReferences(t *testing.T) {
	const base = "https://music.apple.com/"
	for _, c := range []struct{ link, song, album, list string }{
		{"cn/song/title/202/", "202", "", ""},
		{"cn/album/234?i=220&l=zh", "220", "234", ""},
		{"cn/album/曲名/234", "", "234", ""},
		{"cn/playlist/test/pl.sample-12", "", "", "pl.sample-12"},
	} {
		got, ok := reportReference(base + c.link)
		if !ok || got.Country != "cn" || got.SongID != c.song || got.AlbumID != c.album || got.Playlist != c.list {
			t.Errorf("bad report reference %s", c.link)
		}
	}
	for _, link := range []string{"https://music.apple.com.fake/us/song/4", "http://music.apple.com/us/song/4", "https://user@music.apple.com/us/song/4", base + "us/song/2?i=3", base + "us/album/2?i=3&i=4", base + "us/playlist/12", base + "us/artist/13", base + "us/album/h%2fj/123", base + "us/album/..", base + "cn/song/no-id"} {
		if _, ok := reportReference(link); ok {
			t.Errorf("accepted invalid link %s", link)
		}
	}
	a := &asset{listing: listing{metadata: metadata{SongID: "7"}}}
	if attachReference(a, metadata{Country: "us", SongID: "8"}) || a.SongID != "7" || a.Country != "" {
		t.Fatal("changed an existing ID")
	}
}

func TestReportSelectionAndRelocation(t *testing.T) {
	parent := t.TempDir()
	root := filepath.Join(parent, "music")
	if err := os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	raw := tone(4000)
	sum := fmt.Sprintf("%x", sha256.Sum256(raw))
	for _, name := range []string{"歌.wav", "不共享.wav", "取消.wav", "错误.wav", "没有摘要.wav", "已验证.wav"} {
		save(t, filepath.Join(root, name), raw)
	}
	if err := os.Symlink(filepath.Join(root, "不共享.wav"), filepath.Join(root, "链接.wav")); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(parent, "report.json")
	row := func(name, status, digest, id string) string {
		return fmt.Sprintf(`{"status":%q,"url":"https://music.apple.com/us/album/name/20?i=%s&x=private-field","verified":[{"path":%q,"sha256":%q}],"folder":"/do-not-share"}`, status, id, "/Volumes/旧输出/"+name, digest)
	}
	report := `{"id":"private-task","results":[{"output":"不共享.wav"}],"downloads":[` + strings.Join([]string{
		row("歌.wav", "完成", sum, "1"),
		row("歌.wav", "完成", sum, "1"),
		row("取消.wav", "已取消", sum, "2"),
		row("错误.wav", "完成", strings.Repeat("a", 64), "3"),
		row("没有摘要.wav", "完成", "", "4"),
		row("链接.wav", "完成", sum, "5"),
		row("已验证.wav", "已跳过", sum, "6"),
		row("../music/不共享.wav", "完成", sum, "7"),
		row("不存在.wav", "完成", sum, "8"),
		`{"status":"已跳过","folder":"/Volumes/旧输出"}`,
	}, ",") + `]}`
	save(t, path, []byte(report))
	c := config{folder: root, reports: []string{path}, reportRoot: "/Volumes/旧输出"}
	lib, err := loadLibrary(c)
	if err != nil {
		t.Fatal(err)
	}
	defer lib.root.Close()
	if len(lib.tracks) != 2 || lib.ignored != 8 {
		t.Fatalf("counts: %d / %d", len(lib.tracks), lib.ignored)
	}
	check := func(l *library) {
		got := l.availability([]ref{{"song", "us", "1"}, {"album", "us", "20"}, {"song", "us", "2"}, {"song", "us", "6"}, {"song", "cn", "1"}})
		if fmt.Sprint(got.Counts) != "[1 2 0 1 0]" {
			t.Fatal(got.Counts)
		}
	}
	check(lib)
	dest := filepath.Join(parent, "catalog.json")
	if err := lib.writeCatalog(dest, false); err != nil {
		t.Fatal(err)
	}
	if lib.writeCatalog(dest, false) == nil {
		t.Fatal("overwrote catalog")
	}
	b, err := os.ReadFile(dest)
	if err != nil {
		t.Fatal(err)
	}
	for _, s := range []string{"/Volumes", "private-field", "private-task", "do-not-share", "不共享", "music.apple.com", root} {
		if bytes.Contains(b, []byte(s)) {
			t.Fatalf("revealed %q", s)
		}
	}
	copyLib, err := loadLibrary(config{folder: root, manifest: dest})
	if err != nil {
		t.Fatal(err)
	}
	defer copyLib.root.Close()
	check(copyLib)
	for _, bad := range []config{
		{folder: root, reports: c.reports, reportRoot: "/other"}, {folder: root, reportRoot: "/other"},
		{folder: root, reports: c.reports, manifest: dest}, {folder: root, writeCatalog: dest},
		{folder: root, reports: []string{dest}}, {folder: root, reports: []string{path}, artifacts: dest},
	} {
		if _, e := loadLibrary(bad); e == nil {
			t.Fatal("bad report fell back to scanning")
		}
	}
	file := filepath.Join(root, "歌.wav")
	info, err := os.Stat(file)
	if err != nil {
		t.Fatal(err)
	}
	raw[105] ^= 1
	save(t, file, raw)
	if err := os.Chtimes(file, info.ModTime(), info.ModTime()); err != nil {
		t.Fatal(err)
	}
	if _, e := loadLibrary(config{folder: root, manifest: dest}); e == nil {
		t.Fatal("local manifest digest was ignored")
	}
	s := newService(context.Background(), "local", copyLib)
	owner := s.pair(s.renew())
	k := copyLib.search(requestFilter{References: []ref{{"song", "us", "1"}}}).Items[0].Key
	job, status := s.create(owner, randomHex(16), k)
	if status != 201 || waitReady(t, s, owner, job.ID).State != "failed" {
		t.Fatal("published content changed after indexing")
	}
}

func TestReleaseReportDelivery(t *testing.T) {
	dir := os.Getenv("MWB_REPORT_TEST_DIR")
	if dir == "" {
		t.Skip("supply a synthetic directory from tests/reference_reports.py")
	}
	for _, source := range []struct{ name, path string }{
		{"windows-0.4.1", `D:\音乐 Out`},
		{"macos-0.4.1", "/Volumes/旧盘/音乐 Out"},
	} {
		t.Run(source.name, func(t *testing.T) {
			cfg := config{folder: filepath.Join(dir, "music"), reportRoot: source.path,
				reports: []string{filepath.Join(dir, source.name+".json")}}
			lib, err := loadLibrary(cfg)
			if err != nil {
				t.Fatal(err)
			}
			defer lib.root.Close()
			if len(lib.tracks) != 2 || lib.ignored != 1 {
				t.Fatalf("found %d, skipped %d", len(lib.tracks), lib.ignored)
			}
			ep := startTest(t, lib)
			ep.login()
			raw := ep.request("POST", "metadata", `{"links":[{"kind":"album","country":"cn","id":"420"}]}`, nil, 200)
			var result page
			if json.Unmarshal(raw, &result) != nil || result.Total != 2 || len(result.Items) != 2 || result.Unmatched != 0 {
				t.Fatal("missing reference tracks")
			}
			for _, s := range []string{"合成 #1", "ignored-staging", "旧盘", "音乐 Out", "留在本机", "music.apple.com", "sha256", "file://"} {
				if bytes.Contains(raw, []byte(s)) {
					t.Fatalf("report leaked: %s", s)
				}
			}
			for _, a := range result.Items {
				if a.SongID != "901" && a.SongID != "902" {
					t.Fatal("invalid track")
				}
				job := ep.request("POST", "tasks", fmt.Sprintf(`{"asset_id":%q}`, a.Key), map[string]string{"Idempotency-Key": randomHex(16)}, 201)
				var work task
				if json.Unmarshal(job, &work) != nil {
					t.Fatal("invalid job")
				}
				ready := waitReady(t, ep.s, ep.owner, work.ID)
				src, err := os.ReadFile(filepath.Join(dir, "music", "合成 #1 & 100%", a.Title+".wav"))
				if err != nil || ready.State != "ready" || ready.SHA != fmt.Sprintf("%x", sha256.Sum256(src)) {
					t.Fatal("wrong receipt")
				}
				prefix := "tasks/" + ready.ID + "/"
				got := ep.request("GET", prefix+"artifacts", "", map[string]string{"If-Match": `"` + ready.SHA + `"`, "Range": fmt.Sprintf("bytes=0-%d", len(src)-1)}, 206)
				if !bytes.Equal(got, src) {
					t.Fatal("delivery mismatch")
				}
				proof := fmt.Sprintf(`{"received_bytes":%d,"verified_sha256":%q}`, len(src), ready.SHA)
				ep.request("POST", prefix+"verify", proof, nil, 200)
			}
		})
	}
}
