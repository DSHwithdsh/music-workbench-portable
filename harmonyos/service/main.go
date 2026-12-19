// Command mwb-amdl serves existing authorized AMDL artifacts and authorized
// HTTPS objects. It never launches a shell, handles Apple accounts or exports
// protected subscription streams.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const port = "17890"
const lifetime = 12 * time.Hour
const codeLifetime = 120 * time.Second

type config struct {
	collections                                                     []string
	host, link, folder, artifacts, manifest, httpsOrigin, tokenFile string
}

func loadLibrary(c config) (*library, error) {
	var lib = library{index: make(map[string]*asset)}
	if c.artifacts != "" && c.manifest != "" {
		return nil, errors.New("请选择事件文件或授权清单其中之一")
	}
	if c.tokenFile != "" && c.httpsOrigin == "" || c.httpsOrigin != "" && c.manifest == "" {
		return nil, errors.New("远程授权源需要指定清单")
	}
	if c.httpsOrigin != "" {
		token := ""
		if c.tokenFile != "" {
			st, e := os.Lstat(c.tokenFile)
			if e != nil || !st.Mode().IsRegular() || st.Size() > 4096 || st.Mode().Perm()&0077 != 0 {
				return nil, errors.New("授权源凭据文件须为仅当前用户可读的常规文件")
			}
			data, e := os.ReadFile(c.tokenFile)
			if e != nil {
				return nil, errors.New("无法读取授权源凭据")
			}
			token = strings.TrimSpace(string(data))
			if token == "" {
				return nil, errors.New("授权源凭据为空")
			}
		}
		src, e := newOrigin(c.httpsOrigin, token)
		if e != nil {
			return nil, e
		}
		lib.upstream = src
	}
	if c.folder != "" {
		abs, e := filepath.Abs(c.folder)
		home, _ := os.UserHomeDir()
		if e != nil || abs == "/" || abs == home {
			return nil, errors.New("请选择要共享的音乐文件夹")
		}
		real, e := filepath.EvalSymlinks(abs)
		if e != nil || real == "/" || real == home {
			return nil, errors.New("所选音乐文件夹路径无效")
		}
		lib.path = real
		root, e := os.OpenRoot(real)
		if e != nil {
			return nil, errors.New("无法打开所选音乐文件夹")
		}
		lib.root = root
	}
	var err error
	if c.artifacts != "" || c.manifest != "" {
		list := c.manifest
		if c.artifacts != "" {
			list = c.artifacts
		}
		f, e := os.Open(list)
		if e != nil {
			err = errors.New("无法读取下载清单或 AMDL 记录")
		} else {
			if c.artifacts != "" {
				err = lib.events(f)
			} else {
				err = lib.load(f)
			}
			f.Close()
		}
	} else {
		err = lib.scan()
	}
	for _, path := range c.collections {
		if err != nil {
			break
		}
		err = lib.importFile(path)
	}
	if err == nil && len(lib.tracks) == 0 {
		err = errors.New("未找到可下载的音频，请检查目录、格式和清单")
	}
	if err != nil {
		if lib.root != nil {
			lib.root.Close()
		}
		return nil, err
	}
	lib.sort()
	return &lib, nil
}
func validHost(host string) bool {
	ip := net.ParseIP(host)
	return ip != nil && ip.To4() != nil && ip.String() == host && (host == "127.0.0.1" || ip.IsPrivate())
}
func start(c config) error {
	if !validHost(c.host) {
		return errors.New("只允许回环 127.0.0.1 或明确指定的私有 IPv4 地址")
	}
	lib, e := loadLibrary(c)
	if e != nil {
		return e
	}
	if lib.root != nil {
		defer lib.root.Close()
	}
	if lib.upstream != nil {
		defer lib.upstream.client.CloseIdleConnections()
	}
	addr := net.JoinHostPort(c.host, port)
	listener, e := net.Listen("tcp4", addr)
	if e != nil {
		return e
	}
	defer listener.Close()
	cert, pub, e := certificate(time.Now(), c.host)
	if e != nil {
		return e
	}
	fingerprint, e := publicFile(c.link, pub)
	if e != nil {
		return e
	}
	interrupt, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	ctx, cancel := context.WithTimeout(interrupt, lifetime)
	defer cancel()
	s := newService(ctx, addr, lib)
	fmt.Printf("MusicWorkbench · AMDL 下载服务  |  https://%s  |  %d 份  |  跳过 %d 份\n", addr, len(lib.tracks), lib.ignored)
	fmt.Printf("仅共享你选定的音频，最长 12 小时。按 Ctrl+C 停止。\n公开连接文件 %s\n公开文件指纹 %s\n", c.link, fingerprint)
	refresh := func() {
		if code := s.renew(); code != "" {
			fmt.Printf("一次性配对码 (120 s) %s\n", code)
		}
	}
	refresh()
	go func() {
		ticker := time.NewTicker(time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				refresh()
			}
		}
	}()
	return serve(ctx, listener, cert, s)
}
func main() {
	var c config
	flag.StringVar(&c.host, "host", "127.0.0.1", "本机回环，或用户指定的本机私网 IPv4 地址")
	flag.StringVar(&c.link, "public", "MWB-AMDL-"+randomHex(4)+".json", "新建公开连接文件的位置，不覆盖已有文件")
	flag.StringVar(&c.folder, "share", "", "只含有权复制和导出的音频目录。无清单时共享其中的全部支持音频")
	flag.StringVar(&c.artifacts, "artifacts", "", "仅共享此 AMDL 事件文件中已授权且位于 share 下的成品")
	flag.StringVar(&c.manifest, "catalog", "", "仅共享清单里明确允许导出的资料")
	flag.StringVar(&c.httpsOrigin, "origin", "", "仅用于清单内远程对象的固定 HTTPS 前缀")
	flag.StringVar(&c.tokenFile, "origin-token-file", "", "可选授权源令牌文件，仅在服务端使用")
	flag.Func("collection", "可选的专辑或歌单元数据 JSON，仅关联目录内已有歌曲编号，可重复使用", func(name string) error {
		if len(c.collections) >= 100 {
			return errors.New("最多 100 份曲目清单")
		}
		c.collections = append(c.collections, name)
		return nil
	})
	flag.Parse()
	if flag.NArg() != 0 || c.folder == "" && c.manifest == "" {
		flag.Usage()
		os.Exit(2)
	}
	if e := start(c); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
