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
	fetchTo, appleLink, fetchFormat                                 string
	lookupApple                                                     bool
	collections, reports                                            []string
	reportRoot, writeCatalog, writeOrigin                           string
	check, probeOrigin                                              bool
	desktop, linkText                                               bool
	catalogURL                                                      string
	host, link, folder, artifacts, manifest, httpsOrigin, tokenFile string
}

func loadLibrary(c config) (*library, error) {
	var lib = library{index: make(map[string]*asset)}
	if c.desktop && c.host != "127.0.0.1" {
		return nil, errors.New("本机模式只能使用 127.0.0.1")
	}
	if c.linkText && !c.desktop {
		return nil, errors.New("复制连接文本仅用于本机模式")
	}
	if c.catalogURL != "" {
		if c.folder != "" || c.manifest != "" || c.artifacts != "" || len(c.reports) != 0 || c.httpsOrigin != "" {
			return nil, errors.New("在线清单不能与本地目录、任务报告或另一个来源混用")
		}
		base, err := onlineBase(c.catalogURL)
		if err != nil {
			return nil, err
		}
		c.httpsOrigin = base
	}
	if c.artifacts != "" && c.manifest != "" || len(c.reports) > 0 && (c.artifacts != "" || c.manifest != "") {
		return nil, errors.New("任务报告、事件文件和授权清单只能选一种")
	}
	if len(c.reports) == 0 && (c.reportRoot != "" || c.writeCatalog != "" || c.writeOrigin != "") || len(c.reports) > 0 && c.folder == "" {
		return nil, errors.New("请同时指定任务报告 --report 和成品目录 --share")
	}
	if c.writeCatalog != "" && c.writeOrigin != "" {
		return nil, errors.New("请一次生成一种清单")
	}
	if c.probeOrigin && c.httpsOrigin == "" {
		return nil, errors.New("请为 --probe-origin 指定 HTTPS 文件来源")
	}
	if (c.writeCatalog != "" || c.writeOrigin != "") && (len(c.collections) > 0 || c.check) {
		return nil, errors.New("写入成品清单时请勿附加 --check 或 --collection")
	}
	if c.tokenFile != "" && c.httpsOrigin == "" || c.httpsOrigin != "" && c.manifest == "" && c.catalogURL == "" {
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
		if e != nil || filepath.Dir(abs) == abs || abs == home {
			return nil, errors.New("请选择要共享的音乐文件夹")
		}
		real, e := filepath.EvalSymlinks(abs)
		if e != nil || filepath.Dir(real) == real || real == home {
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
	if c.catalogURL != "" {
		err = lib.online(c.catalogURL)
	} else if len(c.reports) > 0 {
		err = lib.readReports(c.reports, c.reportRoot)
	} else if c.artifacts != "" || c.manifest != "" {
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
	if err == nil && c.fetchTo == "" && (c.probeOrigin || c.catalogURL != "") {
		err = lib.probeOrigin(context.Background())
	}
	if err == nil && len(lib.tracks) == 0 {
		err = errors.New("未找到可下载的音频，请检查目录、格式和清单")
	}
	if err != nil {
		if lib.upstream != nil {
			lib.upstream.client.CloseIdleConnections()
		}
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
	if c.lookupApple || c.fetchTo != "" || c.appleLink != "" || c.fetchFormat != "" {
		ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
		defer stop()
		if c.lookupApple && c.fetchTo == "" {
			_, err := lookupApple(ctx, c.appleLink)
			if err == nil {
				fmt.Println("仅查到曲目信息。未指定整曲文件来源，没有下载音频。")
			}
			return err
		}
		if err := checkFetch(c); err != nil {
			return err
		}
		return fetchCommand(ctx, c)
	}
	if c.catalogURL != "" {
		c.probeOrigin = true
	}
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
	if c.writeOrigin != "" {
		c.writeCatalog = c.writeOrigin
	}
	if c.probeOrigin {
		fmt.Printf("已向指定来源逐项核对首字节和文件长度，未提供 %d 份。完整内容在保存前校验。\n", lib.unavailable)
	} else if lib.upstream != nil {
		fmt.Println("远程文件仅按清单列出，未联网检查。可加 --probe-origin 核对可读性。")
	}
	if c.writeCatalog != "" || c.check {
		if c.writeCatalog != "" {
			if err := lib.writeCatalog(c.writeCatalog, c.writeOrigin != ""); err != nil {
				return err
			}
			if c.writeOrigin != "" {
				fmt.Println("已新建 HTTPS 文件清单，未上传音频。请核对服务器上的相对位置。")
			} else {
				fmt.Println("已新建成品清单。仅在自己的设备间传递清单和相对路径不变的音频。")
			}
		}
		fmt.Printf("检查完成 · 索引 %d 份 · 跳过 %d 项。未启动网络服务。\n", len(lib.tracks), lib.ignored)
		return nil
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
	var fingerprint, linkText string
	if c.linkText {
		linkText, fingerprint, e = publicText(pub)
	} else {
		fingerprint, e = publicFile(c.link, pub)
	}
	if e != nil {
		return e
	}
	if c.desktop && !c.linkText {
		created, _ := os.Lstat(c.link)
		defer retireLink(c.link, created, pub)
	}
	interrupt, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	ctx, cancel := context.WithTimeout(interrupt, lifetime)
	defer cancel()
	s := newService(ctx, addr, lib)
	if c.desktop {
		s.desktop = true
		s.stop = cancel
		s.waitUntil = s.now().Add(10 * time.Minute)
	}
	fmt.Printf("MusicWorkbench · AMDL 下载服务  |  https://%s  |  %d 份  |  跳过 %d 份\n", addr, len(lib.tracks), lib.ignored)
	if c.desktop {
		fmt.Println("本机专用。请在 10 分钟内配对，断开连接或会话到期后自动停止。按 Ctrl+C 退出。")
	} else {
		fmt.Println("仅共享你选定的音频，最长 12 小时。按 Ctrl+C 停止。")
	}
	if c.linkText {
		fmt.Printf("在「本机服务设置」选择「粘贴连接文本」，只复制下面以 MWB2. 开头的一整行。\n%s\n", linkText)
	} else {
		fmt.Printf("公开连接文件 %s\n", c.link)
	}
	fmt.Printf("公开文件指纹 %s\n", fingerprint)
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
	flag.StringVar(&c.fetchTo, "fetch-to", "", "从已授权 HTTPS 来源取整曲，核验后新建此目录并退出，不启动服务")
	flag.StringVar(&c.appleLink, "apple-link", "", "仅用 Apple Music 单曲、专辑或歌单链接在上述来源选歌")
	flag.BoolVar(&c.lookupApple, "lookup-apple", false, "向 Apple 公开目录查询单曲或专辑并核对曲长，仅发送地区和编号")
	flag.StringVar(&c.fetchFormat, "fetch-format", "", "限定来源格式 ALAC、AAC、FLAC 或 WAV，不转码")
	flag.BoolVar(&c.desktop, "desktop", false, "仅本机单次配对，断开或到期后自动结束")
	flag.BoolVar(&c.linkText, "link-text", false, "本机模式在终端显示公开连接文本，不写连接文件")
	flag.StringVar(&c.catalogURL, "catalog-url", "", "从固定 HTTPS 清单读取同目录的可导出音频，启动时核对可读性")
	flag.StringVar(&c.host, "host", "127.0.0.1", "本机回环，或用户指定的本机私网 IPv4 地址")
	flag.StringVar(&c.link, "public", "MWB-AMDL-"+randomHex(4)+".json", "新建公开连接文件的位置，不覆盖已有文件")
	flag.StringVar(&c.folder, "share", "", "只含有权复制和导出的音频目录。无清单时共享其中的全部支持音频")
	flag.StringVar(&c.artifacts, "artifacts", "", "仅共享此 AMDL 事件文件中已授权且位于 share 下的成品")
	flag.Func("report", "只读取选定的工作台任务报告 JSON 中校验通过的成品。可重复使用", func(name string) error {
		if name == "" || len(c.reports) >= 100 {
			return errors.New("请选择 1 至 100 份任务报告")
		}
		c.reports = append(c.reports, name)
		return nil
	})
	flag.StringVar(&c.reportRoot, "report-root", "", "报告中原来的输出根目录，迁移 Windows 或 macOS 成品时使用")
	flag.StringVar(&c.writeCatalog, "write-catalog", "", "从任务报告新建便携成品清单并退出，不启动服务")
	flag.StringVar(&c.writeOrigin, "write-origin-catalog", "", "从本地已校验成品离线生成 HTTPS 文件清单，不传送文件")
	flag.BoolVar(&c.probeOrigin, "probe-origin", false, "启动时逐项读取 HTTPS 文件首字节，略过来源明确不提供的项目")
	flag.BoolVar(&c.check, "check", false, "只检查文件和索引并退出，不启动服务")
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
	fetchRequested := false
	flag.Visit(func(f *flag.Flag) {
		if f.Name == "fetch-to" || f.Name == "apple-link" || f.Name == "fetch-format" {
			fetchRequested = true
			if f.Value.String() == "" {
				fmt.Fprintln(os.Stderr, "取歌选项不能为空")
				os.Exit(2)
			}
		}
	})
	lookupOnly := c.lookupApple && c.fetchTo == ""
	if fetchRequested || c.lookupApple {
		flag.Visit(func(f *flag.Flag) {
			if lookupOnly && f.Name != "lookup-apple" && f.Name != "apple-link" {
				fmt.Fprintln(os.Stderr, "单独查询时只需 --lookup-apple 和 --apple-link")
				os.Exit(2)
			}
			switch f.Name {
			case "fetch-to", "apple-link", "lookup-apple", "fetch-format", "catalog-url", "catalog", "origin", "origin-token-file", "collection":
			default:
				fmt.Fprintln(os.Stderr, "取整曲时请勿附加服务、目录共享或其他操作参数")
				os.Exit(2)
			}
		})
	}
	if flag.NArg() != 0 || !lookupOnly && c.folder == "" && c.manifest == "" && c.catalogURL == "" {
		flag.Usage()
		os.Exit(2)
	}
	if e := start(c); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
