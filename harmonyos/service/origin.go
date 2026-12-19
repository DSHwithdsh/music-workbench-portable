package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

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
	if !safeRelative(a.remote) || strings.ContainsAny(a.remote, "%") {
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
