import { common } from '@kit.AbilityKit';
import { fileIo as fs, fileUri } from '@kit.CoreFileKit';
import { unifiedDataChannel, uniformTypeDescriptor, uniformDataStruct } from '@kit.ArkData';

@Entry
@Component
struct DragSource {
  @State state: string = '准备中';
  private entries: uniformDataStruct.FileUri[] = [];

  async aboutToAppear(): Promise<void> {
    const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
    const base = '拖放样本 #1';
    const names = [base + '.wav', '02 - 秋日.wav', base + '.lrc', base + '.png', base + '.cue',
      base + '.ttml', '02 - 秋日.ttml', '错误引用.cue'];
    const resources = ['synthetic.wav', 'second.wav', 'song.lrc', 'cover.png', 'show.cue',
      'song.ttml', 'second.ttml', 'invalid.cue'];
    try {
      for (let i = 0; i < names.length; i++) {
        const bytes = await context.resourceManager.getRawFileContent(resources[i]);
        const path = context.filesDir + '/' + names[i];
        const file = fs.openSync(path, fs.OpenMode.CREATE | fs.OpenMode.WRITE_ONLY | fs.OpenMode.TRUNC);
        try {
          fs.writeSync(file.fd, bytes.buffer);
        } finally {
          fs.closeSync(file.fd);
        }
        const entry: uniformDataStruct.FileUri = {
          uniformDataType: 'general.file-uri', oriUri: fileUri.getUriFromPath(path),
          fileType: i < 2 ? 'general.audio' : i === 3 ? 'general.image' : 'general.file'
        };
        this.entries.push(entry);
      }
      this.state = '已就绪';
    } catch (_) {
      this.state = '生成失败';
    }
  }

  @Builder
  tile(id: string, title: string, indices: number[]) {
    Text(title).id(id).fontSize(15).fontColor(Color.White).textAlign(TextAlign.Center)
      .width(172).height(45).backgroundColor('#AD1743').borderRadius(10).draggable(true)
      .onDragStart((event: DragEvent): DragItemInfo => {
        const data = new unifiedDataChannel.UnifiedData(new unifiedDataChannel.UnifiedRecord(
          uniformTypeDescriptor.UniformDataType.FILE_URI, this.entries[indices[0]]));
        for (let i = 1; i < indices.length; ++i) {
          data.addRecord(new unifiedDataChannel.UnifiedRecord(
            uniformTypeDescriptor.UniformDataType.FILE_URI, this.entries[indices[i]]));
        }
        event.setData(data);
        this.state = '拖放中';
        return { extraInfo: 'synthetic' };
      }).onDragEnd((event: DragEvent) => { this.state = '结果 ' + event.getResult().toString(); })
  }

  build() {
    Column({ space: 13 }) {
      Text('跨应用拖放测试').fontSize(22)
      if (this.entries.length === 8 || this.state === '已就绪') {
        Row({ space: 10 }) {
          this.tile('dragFixture', '拖放样本 #1.wav', [0])
          this.tile('dragTwo', '两首音频', [0, 1])
        }
        Row({ space: 10 }) {
          this.tile('dragMixed', '音频 + 歌词 + 封面', [2, 0, 3])
          this.tile('dragAlbum', '批量匹配 · 两首', [1, 2, 0, 6, 3])
        }
        Row({ space: 10 }) {
          this.tile('dragLyrics', 'LRC 歌词', [2])
          this.tile('dragCover', 'PNG 封面', [3])
        }
        Row({ space: 10 }) {
          this.tile('dragTtml', 'TTML 歌词', [5])
          this.tile('dragConflict', '两个同名歌词', [0, 2, 5])
        }
        Row({ space: 10 }) {
          this.tile('dragCue', '整轨和 CUE', [4, 0])
          this.tile('dragCueOnly', '单独 CUE', [4])
        }
        Row({ space: 10 }) {
          this.tile('dragBadCue', '错误引用', [7])
          this.tile('dragSecond', '另一首音频', [1])
        }
      }
      Text(this.state).fontSize(14)
    }.width('100%').height('100%').justifyContent(FlexAlign.Center)
  }
}
