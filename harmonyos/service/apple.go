package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"time"
)

// Mirror entry/src/main/ets/core/Catalog.ts. Project public catalog results
// onto a data-only schema. No account, preview, artwork or media URLs.
type publicSong struct {
	Kind       string      `json:"kind"`
	ID         json.Number `json:"trackId"`
	AlbumID    json.Number `json:"collectionId"`
	ArtistID   json.Number `json:"artistId"`
	Title      string      `json:"trackName"`
	Artist     string      `json:"artistName"`
	Album      string      `json:"collectionName"`
	DurationMS int64       `json:"trackTimeMillis"`
}

func lookupApple(ctx context.Context, link string) (map[string]metadata, error) {
	client := &http.Client{Timeout: 12 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	songs, err := lookupSongs(ctx, client, link)
	if err != nil {
		return nil, err
	}
	for _, song := range songs {
		fmt.Fprintf(os.Stderr, "Apple 公开目录 · %s · %s · %s · %d 毫秒\n", song.SongID, song.Title, song.Artist, song.DurationMS)
	}
	return songs, nil
}

func lookupSongs(ctx context.Context, client *http.Client, link string) (map[string]metadata, error) {
	id, ok := reportReference(link)
	if !ok || id.Playlist != "" {
		return nil, errors.New("查询 Apple 公开目录请提供单曲或专辑链接")
	}
	number := id.SongID
	if number == "" {
		number = id.AlbumID
	}
	// Both fields are constrained by reportReference. Ignore all tracking parameters.
	address := "https://itunes.apple.com/lookup?id=" + number + "&country=" + id.Country + "&entity=song&limit=200"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, address, nil)
	if err != nil {
		return nil, errors.New("无法建立公开目录查询")
	}
	res, err := client.Do(req)
	if err != nil {
		return nil, errors.New("无法连接 Apple 公开目录，请检查网络")
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return nil, errors.New("Apple 公开目录当前不可用")
	}
	const limit = 2 << 20
	raw, err := io.ReadAll(io.LimitReader(res.Body, limit+1))
	var result struct {
		Results []publicSong `json:"results"`
	}
	if err != nil || len(raw) > limit || json.Unmarshal(raw, &result) != nil || len(result.Results) > 201 {
		return nil, errors.New("无法识别 Apple 公开目录响应")
	}
	songs := map[string]metadata{}
	for _, row := range result.Results {
		if row.Kind != "song" {
			continue
		}
		song := metadata{SongID: row.ID.String(), AlbumID: row.AlbumID.String(), ArtistID: row.ArtistID.String(), Country: id.Country,
			Title: clean(row.Title), Artist: clean(row.Artist), Album: clean(row.Album), DurationMS: row.DurationMS}
		if !decimal.MatchString(song.SongID) || !decimal.MatchString(song.AlbumID) || song.Title == "" || song.DurationMS <= 0 || song.DurationMS > 1<<31-1 ||
			(song.ArtistID != "" && !decimal.MatchString(song.ArtistID)) || (id.SongID != "" && song.SongID != id.SongID) ||
			(id.AlbumID != "" && song.AlbumID != id.AlbumID) {
			continue
		}
		if previous, exists := songs[song.SongID]; exists && previous != song {
			return nil, errors.New("Apple 公开目录中的歌曲编号有冲突")
		}
		songs[song.SongID] = song
	}
	if len(songs) == 0 {
		return nil, errors.New("Apple 公开目录未找到相应地区、编号和时长的歌曲")
	}
	return songs, nil
}
