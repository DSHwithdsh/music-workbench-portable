package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// The ordinary build has no dependency on another application. The isolated
// compatibility build substitutes the upstream progress and artifact writers.
type fetchEvents interface {
	begin(index, total int, size int64) func(int64)
	published(items []manifestItem) error
}
type consoleEvents struct{}

func (consoleEvents) begin(index, total int, size int64) func(int64) {
	fmt.Fprintf(os.Stderr, "接收第 %d/%d 首，共 %d 字节\n", index, total, size)
	last := 0
	return func(n int64) {
		pct := int(100 * n / size)
		if pct >= last+10 || n == size {
			fmt.Fprintf(os.Stderr, "接收 %d%% · %d/%d 字节\n", pct, n, size)
			last = pct
		}
	}
}
func (consoleEvents) published(items []manifestItem) error {
	_, err := fmt.Printf("已核验并保存 %d 份音频和 catalog.json，可在本机服务中选择该目录与清单。\n", len(items))
	return err
}

var fetchOutput fetchEvents = consoleEvents{}

var fetchExt = map[string]string{"ALAC": ".m4a", "AAC": ".m4a", "FLAC": ".flac", "WAV": ".wav"}

func checkFetch(c config) error {
	if c.fetchTo == "" || (c.catalogURL == "" && (c.manifest == "" || c.httpsOrigin == "")) ||
		c.folder != "" || c.desktop || c.linkText || c.check || c.probeOrigin || len(c.reports) != 0 || c.artifacts != "" || c.writeCatalog != "" || c.writeOrigin != "" {
		return errors.New("取整曲请指定 --fetch-to 新目录，并使用 --catalog-url 或 --catalog 加 --origin 指定文件来源")
	}
	if c.fetchFormat != "" && fetchExt[c.fetchFormat] == "" {
		return errors.New("取整曲支持 ALAC、AAC、FLAC 和 WAV")
	}
	if c.appleLink != "" {
		if _, ok := reportReference(c.appleLink); !ok {
			return errors.New("无法识别 Apple Music 单曲、专辑或歌单链接")
		}
	}
	return nil
}

func fetchCommand(ctx context.Context, c config) error {
	dir, err := filepath.Abs(c.fetchTo)
	if err != nil || !newDestination(dir) {
		return errors.New("请在已有文件夹下指定新的保存目录，已有位置不会覆盖")
	}
	var songs map[string]metadata
	if c.lookupApple {
		songs, err = lookupApple(ctx, c.appleLink)
		if err != nil {
			return err
		}
	}
	lib, err := loadLibrary(c)
	if err != nil {
		return err
	}
	defer lib.upstream.client.CloseIdleConnections()
	rows, err := lib.fetchSelection(c.appleLink, c.fetchFormat, songs)
	if err != nil {
		return err
	}
	return lib.fetch(ctx, rows, dir, fetchOutput)
}

func newDestination(dir string) bool {
	parent, e := os.Stat(filepath.Dir(dir))
	if e != nil || !parent.IsDir() || strings.HasPrefix(filepath.Base(dir), ".") {
		return false
	}
	_, e = os.Lstat(dir)
	return errors.Is(e, os.ErrNotExist)
}

// Apple links identify recordings only. All audio comes from the explicitly
// configured file service. Never guess a media URL from an identifier.
func (lib *library) fetchSelection(link, format string, songs map[string]metadata) ([]*asset, error) {
	var refs []ref
	var id metadata
	if link != "" {
		var ok bool
		if id, ok = reportReference(link); !ok {
			return nil, errors.New("音乐链接无效")
		}
		r := ref{Country: id.Country}
		switch {
		case id.SongID != "":
			r.Kind, r.ID = "song", id.SongID
		case id.AlbumID != "":
			r.Kind, r.ID = "album", id.AlbumID
		default:
			r.Kind, r.ID = "playlist", id.Playlist
		}
		refs = []ref{r}
	}
	var rows []*asset
	seen := make(map[string]bool)
	for _, a := range lib.order(refs) {
		if format != "" && a.Format != format {
			continue
		}
		if id.SongID != "" && id.AlbumID != "" && a.AlbumID != "" && id.AlbumID != a.AlbumID {
			continue
		}
		if id.Playlist != "" && !lib.match(a, ref{Kind: "playlist", ID: id.Playlist, Country: id.Country}) {
			continue
		}
		v := *a
		if songs != nil {
			song, ok := songs[a.SongID]
			if !ok || !attachReference(&v, song) {
				return nil, errors.New("来源编号与 Apple 公开目录不符")
			}
			if v.DurationMS != 0 && !lengthMatches(v.DurationMS, song.DurationMS) {
				return nil, errors.New("来源声明的时长与 Apple 公开目录不符")
			}
			v.DurationMS = song.DurationMS
			textIfEmpty(&v.Artist, song.Artist)
			textIfEmpty(&v.Album, song.Album)
			textIfEmpty(&v.ArtistID, song.ArtistID)
		}
		if a.remote == "" || fetchExt[a.Format] == "" || !digestPattern.MatchString(a.digest) || v.DurationMS <= 0 || v.DurationMS > 1<<31-1 {
			return nil, errors.New("选中项目需要可导出的 HTTPS 文件、支持的格式、校验值和已知曲长")
		}
		if (link != "" && a.SongID == "") || seen[a.SongID] {
			return nil, errors.New("来源缺少单曲编号或同曲有多个版本，请限定 --fetch-format 或调整清单")
		}
		seen[a.SongID] = true
		textIfEmpty(&v.Country, id.Country)
		if id.Playlist != "" {
			v.Playlist = id.Playlist
		}
		rows = append(rows, &v)
	}
	if len(rows) == 0 {
		return nil, errors.New("当前文件来源未找到匹配的整曲，请核对编号、地区和格式")
	}
	if link == "" && len(rows) != 1 {
		return nil, errors.New("来源包含多首歌曲，请用 --apple-link 指定单曲、专辑或歌单")
	}
	return rows, nil
}

func trackFileName(index int, a *asset) string {
	title := strings.Map(func(r rune) rune {
		if strings.ContainsRune("/\\:*?\"<>|", r) {
			return '_'
		}
		return r
	}, a.Title)
	if s := []rune(title); len(s) > 48 {
		title = string(s[:48])
	}
	return fmt.Sprintf("%03d %s%s", index, strings.TrimRight(title, " ."), fetchExt[a.Format])
}

// Stage a new, private directory on the selected disk. Nothing is published
// until every recording and the portable catalog have passed their checks.
func (lib *library) fetch(ctx context.Context, rows []*asset, dir string, output fetchEvents) error {
	if len(rows) == 0 || lib.upstream == nil || !newDestination(dir) {
		return errors.New("文件来源或保存位置无效")
	}
	stage, err := os.MkdirTemp(filepath.Dir(dir), ".mwb-incoming-")
	if err != nil {
		return errors.New("无法在所选磁盘暂存文件，请检查权限或可用空间")
	}
	root, err := os.OpenRoot(stage)
	if err != nil {
		os.Remove(stage)
		return errors.New("无法打开暂存目录")
	}
	published := false
	var created []string
	defer func() {
		if !published {
			for _, name := range created {
				root.Remove(name)
			}
		}
		root.Close()
		if !published {
			os.Remove(stage)
		}
	}()
	create := func(name string) (*os.File, error) {
		f, e := root.OpenFile(name, os.O_RDWR|os.O_CREATE|os.O_EXCL, 0600)
		if e == nil {
			created = append(created, name)
		}
		return f, e
	}
	catalog := manifest{Version: 1}
	for i, a := range rows {
		if err := ctx.Err(); err != nil {
			return err
		}
		name := trackFileName(i+1, a)
		file, e := create(name)
		if e != nil {
			return errors.New("无法新建临时音频，请检查所选磁盘")
		}
		progress := output.begin(i+1, len(rows), a.Size)
		e = lib.upstream.receive(ctx, a, file, name, progress)
		closeErr := file.Close()
		if e != nil {
			return fmt.Errorf("第 %d 首未保存，%w", i+1, e)
		}
		if closeErr != nil {
			return errors.New("写入未完成，请检查所选磁盘")
		}
		catalog.Items = append(catalog.Items, manifestItem{metadata: a.metadata, Path: name, SHA256: a.digest, Export: true})
	}
	data, e := json.Marshal(catalog)
	if e != nil || len(data)+1 > 12<<20 {
		return errors.New("本地清单过大，请分批取歌")
	}
	f, e := create("catalog.json")
	if e != nil {
		return errors.New("无法新建本地清单")
	}
	_, e = f.Write(append(data, '\n'))
	if e == nil {
		e = f.Sync()
	}
	if closeErr := f.Close(); e != nil || closeErr != nil {
		return errors.New("本地清单写入失败")
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	original, err := root.Stat(".")
	now, statErr := os.Lstat(stage)
	if err != nil || statErr != nil || !os.SameFile(original, now) || !newDestination(dir) || os.Rename(stage, dir) != nil {
		return errors.New("保存位置已变化或被占用，未替换原有文件")
	}
	published = true
	if err := output.published(catalog.Items); err != nil {
		return errors.New("音频与清单已保存，成品事件输出失败")
	}
	return nil
}

// Retry the same range only. A refusal or a missing object is final.
func (o *origin) receive(ctx context.Context, a *asset, f *os.File, name string, progress func(int64)) error {
	for pos := int64(0); pos < a.Size; {
		hi := min(pos+chunk, a.Size) - 1
		for attempt := 0; ; attempt++ {
			if err := ctx.Err(); err != nil {
				return err
			}
			data, status := o.get(ctx, a, pos, hi)
			switch status {
			case 200:
				if _, err := f.Write(data); err != nil {
					return errors.New("磁盘写入失败")
				}
				pos += int64(len(data))
				progress(pos)
			case 403, 404:
				return errors.New("文件来源未提供该曲目")
			default:
				if err := ctx.Err(); err != nil {
					return err
				}
				if attempt >= 2 {
					return errors.New("分段传输失败，请检查网络和来源文件")
				}
				select {
				case <-ctx.Done():
					return ctx.Err()
				case <-time.After(time.Duration(attempt+1) * 250 * time.Millisecond):
				}
				continue
			}
			break
		}
	}
	if err := f.Sync(); err != nil {
		return errors.New("磁盘写入失败")
	}
	h := sha256.New()
	n, e := io.Copy(h, io.NewSectionReader(f, 0, a.Size))
	if e != nil || n != a.Size || hex.EncodeToString(h.Sum(nil)) != a.digest {
		return errors.New("实际文件与来源声明的 SHA-256 不一致")
	}
	return verifyTrack(f, name, a)
}
