package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"os"
	"sort"
)

// Optional catalogue input in the same shape as Windows collection_tracks.
// A collection can connect IDs of already offered audio. It cannot publish
// another file or supply a location, chunk, token, or network request.
type catalogCollection struct {
	positions map[string]int
}
type selection struct {
	Links []ref `json:"links"`
}
type matches struct {
	Counts []int `json:"counts"`
}

func (lib *library) importCollection(in io.Reader) error {
	const capBytes = 16 << 20
	bad := errors.New("曲目清单无效，请使用包含歌曲编号的专辑或歌单 JSON")
	b, e := io.ReadAll(io.LimitReader(in, capBytes+1))
	if e != nil || len(b) > capBytes {
		return bad
	}
	b = bytes.TrimSpace(bytes.TrimPrefix(b, []byte{0xef, 0xbb, 0xbf}))
	if !bytes.HasPrefix(b, []byte("{")) {
		_, tail, ok := bytes.Cut(b, []byte("AMDL_JSON_START"))
		if !ok {
			return bad
		}
		data, _, ok := bytes.Cut(tail, []byte("AMDL_JSON_END"))
		if !ok {
			return bad
		}
		b = bytes.TrimSpace(data)
	}
	var list struct {
		Header struct {
			ID         string `json:"id"`
			Attributes struct {
				Artist string `json:"artistName"`
			} `json:"attributes"`
			Type string `json:"type"`
		} `json:"albumData"`
		Tracks []struct {
			amItem
			Nested *amItem `json:"trackData"`
		} `json:"tracks"`
	}
	if json.Unmarshal(b, &list) != nil || len(list.Tracks) < 1 || len(list.Tracks) > maxEntries || len(lib.collections) >= 100 {
		return bad
	}
	group := list.Header
	kind := "album"
	switch group.Type {
	case "playlists":
		if !playlistID.MatchString(group.ID) {
			return bad
		}
		kind = "playlist"
	case "albums", "":
		if !decimal.MatchString(group.ID) {
			return bad
		}
	default:
		return bad
	}
	key := kind + "/" + group.ID
	if lib.collections == nil {
		lib.collections = make(map[string]catalogCollection)
	}
	if _, dup := lib.collections[key]; dup {
		return bad
	}
	pool := make(map[string][]*asset)
	for _, a := range lib.tracks {
		if a.SongID != "" {
			pool[a.SongID] = append(pool[a.SongID], a)
		}
	}
	positions := make(map[string]int)
	// Validate the full list before applying metadata. Do not infer identifiers from names.
	for i, row := range list.Tracks {
		track := row.amItem
		if row.Nested != nil {
			track = *row.Nested
		}
		if !decimal.MatchString(track.ID) || !validDuration(track.Attributes.DurationMS) {
			return bad
		}
		if _, duplicate := positions[track.ID]; !duplicate {
			positions[track.ID] = i
		}
	}
	for _, row := range list.Tracks {
		track := row.amItem
		if row.Nested != nil {
			track = *row.Nested
		}
		for _, a := range pool[track.ID] {
			if kind == "album" {
				if a.AlbumID != "" && a.AlbumID != group.ID {
					continue
				}
				a.AlbumID = group.ID
				textIfEmpty(&a.AlbumArtist, track.Attributes.AlbumArtist)
				textIfEmpty(&a.AlbumArtist, group.Attributes.Artist)
			}
			if d := track.Relationships.Artists.Data; len(d) > 0 && decimal.MatchString(d[0].ID) && a.ArtistID == "" {
				a.ArtistID = d[0].ID
			}
			textIfEmpty(&a.Artist, track.Attributes.Artist)
			textIfEmpty(&a.Album, track.Attributes.Album)
			a.DurationMS = max(a.DurationMS, track.Attributes.DurationMS)
			if num := track.Attributes.Track; a.Track == 0 && num > 0 && num <= 99999 {
				a.Track = num
			}
			if disc := track.Attributes.Disc; a.Disc == 0 && disc > 0 && disc <= 9999 {
				a.Disc = disc
			}
		}
	}
	lib.collections[key] = catalogCollection{positions: positions}
	return nil
}

func (lib *library) importFile(path string) error {
	file, e := os.Open(path)
	if e != nil {
		return errors.New("无法读取曲目清单")
	}
	defer file.Close()
	return lib.importCollection(file)
}

func (lib *library) match(a *asset, r ref) bool {
	if a.match(r) {
		return true
	}
	if r.Kind != "playlist" || (a.Country != "" && a.Country != r.Country) {
		return false
	}
	_, ok := lib.collections["playlist/"+r.ID].positions[a.SongID]
	return ok
}

func (lib *library) order(refs []ref) []*asset {
	if len(refs) == 0 {
		return lib.tracks
	}
	result := make([]*asset, 0)
	seen := make(map[string]bool)
	for _, r := range refs {
		var list []*asset
		for _, a := range lib.tracks {
			if !seen[a.Key] && lib.match(a, r) {
				list = append(list, a)
				seen[a.Key] = true
			}
		}
		if r.Kind == "playlist" {
			order := lib.collections["playlist/"+r.ID].positions
			sort.SliceStable(list, func(i, j int) bool {
				a, b := list[i], list[j]
				ai, ok := order[a.SongID]
				if !ok {
					ai = maxEntries + a.position
				}
				bi, ok := order[b.SongID]
				if !ok {
					bi = maxEntries + b.position
				}
				return ai < bi
			})
		} else if r.Kind == "album" {
			sort.SliceStable(list, func(i, j int) bool {
				if list[i].Disc != list[j].Disc {
					return list[i].Disc < list[j].Disc
				}
				return list[i].Track < list[j].Track
			})
		}
		result = append(result, list...)
	}
	return result
}

// Counts distinct recordings, not alternate encodes of the same Apple song.
func (lib *library) availability(links []ref) matches {
	result := matches{Counts: make([]int, len(links))}
	for i, r := range links {
		known := make(map[string]bool)
		for _, a := range lib.tracks {
			if !lib.match(a, r) {
				continue
			}
			if a.SongID != "" {
				if known[a.SongID] {
					continue
				}
				known[a.SongID] = true
			}
			result.Counts[i]++
		}
	}
	return result
}
