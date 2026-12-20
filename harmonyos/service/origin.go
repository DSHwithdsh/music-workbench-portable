package main

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"
	"unicode"
)

// Resolve the file root from an explicit owner-supplied URL only. The
// document never controls the host, token, or a local directory.
func onlineBase(raw string) (string, error) {
	u, err := url.Parse(raw)
	if err != nil || len(raw) > 2048 || u.Scheme != "https" || u.Hostname() == "" ||
		u.User != nil || u.Opaque != "" || strings.ContainsAny(raw, "?#") ||
		!strings.HasPrefix(u.Path, "/") || strings.Contains(strings.ToLower(u.EscapedPath()), "%2f") ||
		!safeObject(u.Path[1:]) {
		return "", errors.New("请使用固定的 HTTPS 清单链接，不含账号、查询参数或片段")
	}
	u.Path = u.Path[:strings.LastIndexByte(u.Path, '/')+1]
	u.RawPath = ""
	return u.String(), nil
}

func (lib *library) online(raw string) error {
	base, err := onlineBase(raw)
	o := lib.upstream
	if err != nil || o == nil || lib.root != nil || base != o.base.String() {
		return errors.New("在线清单与文件来源不一致")
	}
	req, err := http.NewRequest(http.MethodGet, raw, nil)
	if err != nil {
		return errors.New("请检查在线清单链接")
	}
	if o.token != "" {
		req.Header.Set("Authorization", "Bearer "+o.token)
	}
	req.Header.Set("Accept-Encoding", "identity")
	const limit = 2 << 20
	res, err := o.client.Do(req)
	if err != nil {
		return errors.New("无法连接在线清单，请检查网络和服务器证书")
	}
	defer res.Body.Close()
	if res.StatusCode == 401 || res.StatusCode == 403 {
		return errors.New("当前来源不允许读取清单，请检查文件服务授权")
	}
	if res.StatusCode != 200 || res.ContentLength > limit ||
		(res.Header.Get("Content-Encoding") != "" && !strings.EqualFold(res.Header.Get("Content-Encoding"), "identity")) {
		return errors.New("在线清单需直接返回未压缩的文件，最大 2 MiB")
	}
	body, err := io.ReadAll(io.LimitReader(res.Body, limit+1))
	if err != nil || len(body) > limit {
		return errors.New("在线清单过大或读取失败")
	}
	return lib.load(bytes.NewReader(body))
}

// A source is a fixed, owner-configured HTTPS prefix, never a URL supplied
// by the HAP. Access to a remote object is checked by its origin on every range.
type origin struct {
	base   *url.URL
	token  string
	client *http.Client
}

func newOrigin(raw, token string) (*origin, error) {
	u, e := url.Parse(raw)
	if e != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.Opaque != "" || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		strings.ContainsAny(token, "\n\r\t ") || len(token) > 4096 {
		return nil, errors.New("授权源必须是固定 HTTPS 地址，不能包含用户信息、参数或片段")
	}
	if !strings.HasSuffix(u.Path, "/") {
		u.Path += "/"
	}
	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.Proxy = nil
	return &origin{base: u, token: token, client: &http.Client{Transport: tr, Timeout: 12 * time.Second, CheckRedirect: func(_ *http.Request, _ []*http.Request) error { return http.ErrUseLastResponse }}}, nil
}
func (o *origin) get(ctx context.Context, a *asset, lo, hi int64) ([]byte, int) {
	if !safeObject(a.remote) {
		return nil, 403
	}
	u := *o.base
	u.RawPath = ""
	u.Path += a.remote
	req, e := http.NewRequestWithContext(ctx, "GET", u.String(), nil)
	if e != nil {
		return nil, 502
	}
	if o.token != "" {
		req.Header.Set("Authorization", "Bearer "+o.token)
	}
	req.Header.Set("Accept-Encoding", "identity")
	req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", lo, hi))
	r, e := o.client.Do(req)
	if e != nil {
		return nil, 502
	}
	defer r.Body.Close()
	if r.StatusCode == 401 || r.StatusCode == 403 {
		return nil, 403
	}
	if r.StatusCode == 404 || r.StatusCode == 410 {
		return nil, 404
	}
	if coding := r.Header.Get("Content-Encoding"); coding != "" && !strings.EqualFold(coding, "identity") {
		return nil, 502
	}
	if r.StatusCode != 206 || r.Header.Get("Content-Range") != fmt.Sprintf("bytes %d-%d/%d", lo, hi, a.Size) ||
		(r.ContentLength >= 0 && r.ContentLength != hi-lo+1) {
		return nil, 502
	}
	data, e := io.ReadAll(io.LimitReader(r.Body, hi-lo+2))
	if e != nil || int64(len(data)) != hi-lo+1 {
		return nil, 502
	}
	return data, 200
}

// URL.Path escapes a literal percent sign once. Reject paths that already
// look encoded, including encoded separators, before every request.
var encodedComponent = regexp.MustCompile("%[0-9A-Fa-f]{2}")

func safeObject(name string) bool {
	return safeRelative(name) && !encodedComponent.MatchString(name) && strings.IndexFunc(name, unicode.IsControl) < 0
}

// Explicit startup preflight only. Keep the index stable throughout a
// session. A failing network is not an empty library. The full digest is
// still checked by the receiving app before publishing a file.
func (lib *library) probeOrigin(ctx context.Context) error {
	if lib.upstream == nil {
		return errors.New("请指定 HTTPS 文件来源")
	}
	var unavailable []*asset
	ready := make([]*asset, 0, len(lib.tracks))
	checked := 0
	for _, a := range lib.tracks {
		if a.remote != "" {
			checked++
			_, status := lib.upstream.get(ctx, a, 0, 0)
			switch status {
			case 200:
			case 403, 404:
				unavailable = append(unavailable, a)
				continue
			default:
				return fmt.Errorf("未能核对 HTTPS 文件源第 %d 项，请检查连接、文件长度和分段读取支持后重试", checked)
			}
		}
		ready = append(ready, a)
	}
	if checked == 0 {
		return errors.New("清单没有 HTTPS 文件可核对")
	}
	if len(ready) == 0 {
		return errors.New("来源未提供清单中的文件，请核对存放位置和访问权限")
	}
	for _, a := range unavailable {
		delete(lib.index, a.Key)
	}
	lib.tracks = ready
	lib.unavailable = len(unavailable)
	lib.ignored += len(unavailable)
	return nil
}
