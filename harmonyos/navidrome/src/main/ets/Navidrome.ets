import { common } from '@kit.AbilityKit';
import { Action, Caption, Heading, InfoBadge } from 'mwbkit';
import { Folder, Playlist, Song, validKey } from './NavProtocol';
import { NavSession } from './NavSession';

export interface PanelHost {
  duration: (ms: number) => string;
}

@ComponentV2
export struct NavidromePanel {
  @Require @Param host: PanelHost;
  @Local view: NavSession = new NavSession();
  @Local address: string = '';
  @Local secret: string = '';
  @Local listChoice: number = 0;
  @Local confirmRemove: boolean = false;
  @Local panelWidth: number = 700;

  aboutToAppear(): void {
    this.view.open(this.getUIContext().getHostContext() as common.UIAbilityContext);
  }

  aboutToDisappear(): void {
    this.clearInput();
    this.view.close();
  }

  private clearInput(): void {
    this.secret = '';
    this.address = '';
    this.confirmRemove = false;
  }

  private submit(saved: boolean): void {
    if (this.view.busy) return;
    this.confirmRemove = false;
    if (saved) {
      this.clearInput();
      this.view.connect();
    } else {
      const key = this.secret;
      this.secret = '';
      this.view.connect({ base: this.address.trim(), key: key });
    }
  }

  @Builder
  login() {
    if (this.view.saved) {
      Row({ space: 8 }) {
        if (this.confirmRemove) {
          Caption({ value: '移除本机保存的地址与密钥？' })
          Blank()
          Action({ label: '保留', run: () => { this.confirmRemove = false; } })
          Action({ label: '确认移除', available: !this.view.busy, run: () => {
            this.confirmRemove = false;
            this.view.forget();
          } })
        } else {
          Action({ label: '使用已保存的连接', primary: true, available: !this.view.busy, run: () => this.submit(true) })
          Blank()
          Action({ label: '移除连接', available: !this.view.busy, run: () => { this.confirmRemove = true; } })
        }
      }.width('100%')
    }
    TextInput({ text: this.address, placeholder: 'https://music.example.com/navidrome/' }).id('ndBase')
      .height(40).fontSize(15).maxLength(1024).borderRadius(10).enableAutoFill(false)
      .backgroundColor($r('app.color.canvas')).fontColor($r('app.color.ink')).caretColor($r('app.color.accent'))
      .enabled(!this.view.busy).onChange((s: string) => {
        if (s !== this.address) this.secret = '';
        this.address = s;
      })
    Row({ space: 10 }) {
      TextInput({ text: this.secret, placeholder: 'Navidrome API 密钥' }).id('ndSecret')
        .type(InputType.Password).maxLength(64).height(40).fontSize(15).borderRadius(10).layoutWeight(1)
        .showPasswordIcon(false).enableAutoFill(false).copyOption(CopyOptions.None).enabled(!this.view.busy)
        .backgroundColor($r('app.color.canvas')).fontColor($r('app.color.ink')).caretColor($r('app.color.accent'))
        .onChange((s: string) => { this.secret = s; }).onSubmit(() => this.submit(false))
      if (this.view.busy) {
        Action({ label: '取消连接', run: () => this.view.disconnect() })
      } else {
        Action({ label: '连接服务器', primary: true, available: !!this.address.trim() && validKey(this.secret),
          run: () => this.submit(false) })
      }
    }.width('100%')
    Text('在自己的服务器「播放器和 API 密钥」中创建密钥。使用 HTTPS 主页地址，登录后可选择保存。')
      .fontSize(14).lineHeight(21).fontColor($r('app.color.muted'))
  }

  @Builder
  commands() {
    Row({ space: 8 }) {
      Text(this.view.server).layoutWeight(1).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        .fontSize(14).fontColor($r('app.color.muted'))
      if (this.view.vault && !this.view.saved) {
        Action({ label: '保存连接', available: !this.view.busy, run: () => { this.view.save(); } })
      }
      Action({ label: '断开', run: () => { this.clearInput(); this.view.disconnect(); } })
    }.width('100%')
    Row({ space: 7 }) {
      Action({ label: '歌曲', primary: this.view.tab === 'tracks', available: !this.view.busy,
        run: () => { this.view.browse('tracks'); } })
      Action({ label: '收藏', primary: this.view.tab === 'favorites', available: !this.view.busy,
        run: () => { this.view.browse('favorites'); } })
      Action({ label: '歌单', primary: this.view.tab === 'lists' || this.view.tab === 'playlist',
        available: !this.view.busy, run: () => { this.view.browse('lists'); } })
      Blank()
      Caption({ value: '允许修改' })
      Toggle({ type: ToggleType.Switch, isOn: this.view.mutable }).id('ndWritable')
        .accessibilityText('允许修改服务器收藏、评分和歌单').selectedColor($r('app.color.action'))
        .enabled(!this.view.busy).onChange((enabled: boolean) => {
          this.view.mutable = enabled;
          this.view.picking = undefined;
        })
    }.width('100%')
    if (this.view.tab === 'tracks' || this.view.tab === 'favorites') {
      Row({ space: 8 }) {
        Select(this.view.folders.map((f: Folder): SelectOption => ({ value: f.name })))
          .value(this.view.folders[this.view.folder]?.name ?? '').selected(this.view.folder).font({ size: 14 })
          .fontColor($r('app.color.ink')).backgroundColor($r('app.color.canvas'))
          .constraintSize({ maxWidth: this.panelWidth * 0.34 }).enabled(!this.view.busy)
          .onSelect((i: number) => this.view.folderAt(i))
        if (this.view.tab === 'tracks') {
          Search({ value: this.view.term, placeholder: '搜索服务器音乐库' }).id('ndSearch')
            .layoutWeight(1).height(38).maxLength(160).enabled(!this.view.busy)
            .fontColor($r('app.color.ink')).backgroundColor($r('app.color.canvas')).caretStyle({ color: $r('app.color.accent') })
            .onChange((s: string) => { this.view.term = s; })
            .onSubmit(() => { this.view.browse('tracks'); })
          Action({ label: '搜索', available: !this.view.busy, run: () => { this.view.browse('tracks'); } })
        } else {
          Blank()
          Action({ label: '刷新收藏', available: !this.view.busy, run: () => { this.view.browse('favorites'); } })
        }
      }.width('100%')
    } else if (this.view.tab === 'playlist') {
      Row({ space: 8 }) {
        Action({ label: '返回歌单', available: !this.view.busy, run: () => { this.view.browse('lists'); } })
        Text(this.view.activeList?.name ?? '').layoutWeight(1).maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis }).fontSize(15).fontColor($r('app.color.ink'))
      }.width('100%')
    } else {
      Caption({ value: '当前账号可访问的歌单' })
    }
  }

  @Builder
  edit(row: Song) {
    Row({ space: 6 }) {
      Action({ label: row.favorite ? '取消收藏' : '收藏歌曲', available: !this.view.busy,
        run: () => { this.view.change(row); } })
      Select(['无评分', '1 星', '2 星', '3 星', '4 星', '5 星'].map((s: string): SelectOption => ({ value: s })))
        .selected(row.rating).value(row.rating ? row.rating.toString() + ' 星' : '无评分')
        .font({ size: 14 }).fontColor($r('app.color.ink')).backgroundColor($r('app.color.canvas'))
        .enabled(!this.view.busy).onSelect((i: number) => {
          if (i !== row.rating) this.view.change(row, i);
        })
      Action({ label: '加入歌单', available: !this.view.busy, run: () => {
        this.listChoice = 0;
        this.view.chooseList(row);
      } })
    }
  }

  @Builder
  track(row: Song) {
    Column({ space: 7 }) {
      Divider().color($r('app.color.line'))
      Row({ space: 10 }) {
        Column({ space: 6 }) {
          Text(row.title).fontSize(16).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
            .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
          Caption({ value: [row.artist, row.album, row.format, row.seconds ? this.host.duration(row.seconds * 1000) : '']
            .filter((v: string) => !!v).join(' · ') })
        }.layoutWeight(1).alignItems(HorizontalAlign.Start)
        if (this.view.mutable && this.panelWidth >= 645) {
          this.edit(row)
        } else if (!this.view.mutable && (row.favorite || row.rating)) {
          InfoBadge({ text: (row.favorite ? '已收藏 ' : '') + (row.rating ? row.rating.toString() + ' 星' : '') })
        }
      }.width('100%')
      if (this.view.mutable && this.panelWidth < 645) {
        this.edit(row)
      }
    }.width('100%').alignItems(HorizontalAlign.Start)
  }

  @Builder
  results() {
    if (this.view.picking) {
      Column({ space: 8 }) {
        Caption({ value: '将「' + this.view.picking.title + '」加入歌单' })
        Row({ space: 8 }) {
          Select(this.view.playlists.map((p: Playlist): SelectOption => ({ value: p.name })))
            .selected(this.listChoice).value(this.view.playlists[this.listChoice]?.name ?? '').font({ size: 14 })
            .fontColor($r('app.color.ink')).backgroundColor($r('app.color.canvas'))
            .layoutWeight(1).enabled(!this.view.busy).onSelect((i: number) => { this.listChoice = i; })
          Action({ label: '取消', available: !this.view.busy, run: () => { this.view.picking = undefined; } })
          Action({ label: '确认加入', primary: true, available: !this.view.busy,
            run: () => { this.view.addToList(this.listChoice); } })
        }.width('100%')
      }.padding(12).borderRadius(10).backgroundColor($r('app.color.tint')).alignItems(HorizontalAlign.Start)
    } else {
      ForEach(this.view.listPage, (list: Playlist) => {
        Row({ space: 12 }) {
          Text(list.name).fontSize(16).fontColor($r('app.color.ink')).layoutWeight(1)
            .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
          Caption({ value: list.count.toString() + ' 首' })
          Action({ label: '查看歌单', available: !this.view.busy,
            run: () => { this.view.browse('playlist', 0, list); } })
        }.width('100%')
      }, (list: Playlist) => this.view.revision.toString() + '/' + list.id)
      ForEach(this.view.rows, (row: Song, index: number) => {
        this.track(row)
      }, (row: Song, index: number) => this.view.revision.toString() + '/' + index.toString() + '/' + row.id)
      if (this.view.page || this.view.more) {
        Row({ space: 10 }) {
          Action({ label: '上一页', available: this.view.page > 0 && !this.view.busy,
            run: () => { this.view.turnPage(-1); } })
          Caption({ value: '第 ' + (this.view.page + 1).toString() + ' 页' })
          Action({ label: '下一页', available: this.view.more && !this.view.busy,
            run: () => { this.view.turnPage(1); } })
        }.width('100%').justifyContent(FlexAlign.Center)
      }
    }
  }

  build() {
    Column({ space: 12 }) {
      Row({ space: 12 }) {
        Heading({ title: 'Navidrome' })
        InfoBadge({ text: this.view.connected ? '已连接' : this.view.enabled ? '已启用' : '已停用' })
        Blank()
        Toggle({ type: ToggleType.Switch, isOn: this.view.enabled }).id('ndEnabled')
          .accessibilityText('启用 Navidrome').selectedColor($r('app.color.action'))
          .onChange((enabled: boolean) => { this.clearInput(); this.view.toggle(enabled); })
      }.width('100%')
      if (this.view.enabled) {
        if (this.view.connected) {
          this.commands()
        } else {
          this.login()
        }
        if (this.view.notice || this.view.busy) {
          Text(this.view.busy ? '正在处理…' : this.view.notice).id('ndNotice').fontSize(14).lineHeight(21)
            .fontColor(this.view.failure ? $r('app.color.danger') : $r('app.color.accent'))
        }
        if (this.view.connected) {
          this.results()
        }
      } else {
        Caption({ value: '启用后手动连接自己的音乐服务器。停用时会断开连接。' })
      }
    }.padding(20).width('100%').borderRadius(16).backgroundColor($r('app.color.surface'))
    .alignItems(HorizontalAlign.Start).onAreaChange((_, size: Area) => { this.panelWidth = Number(size.width); })
  }
}
