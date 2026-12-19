import { common } from '@kit.AbilityKit';
import { fileIo as fs, fileUri } from '@kit.CoreFileKit';
import { unifiedDataChannel, uniformTypeDescriptor, uniformDataStruct } from '@kit.ArkData';

@Entry
@Component
struct DragSource {
  @State state: string = '准备中';
  private uri: string = '';

  async aboutToAppear(): Promise<void> {
    const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
    try {
      const bytes = await context.resourceManager.getRawFileContent('synthetic.wav');
      const path = context.filesDir + '/拖放样本 #1.wav';
      const file = fs.openSync(path, fs.OpenMode.CREATE | fs.OpenMode.WRITE_ONLY | fs.OpenMode.TRUNC);
      try {
        fs.writeSync(file.fd, bytes.buffer);
      } finally {
        fs.closeSync(file.fd);
      }
      this.uri = fileUri.getUriFromPath(path);
      this.state = '已就绪';
    } catch (_) {
      this.state = '生成失败';
    }
  }

  build() {
    Column({ space: 24 }) {
      Text('跨应用拖放测试').fontSize(22)
      Text('拖放样本 #1.wav').id('dragFixture').fontSize(18).fontColor(Color.White)
        .padding(24).backgroundColor('#AD1743').borderRadius(12).draggable(true)
        .onDragStart((event: DragEvent): DragItemInfo => {
          const entry: uniformDataStruct.FileUri = {
            uniformDataType: 'general.file-uri', oriUri: this.uri, fileType: 'general.audio'
          };
          const data = new unifiedDataChannel.UnifiedData(new unifiedDataChannel.UnifiedRecord(
            uniformTypeDescriptor.UniformDataType.FILE_URI, entry));
          event.setData(data);
          this.state = '拖放中';
          return { extraInfo: 'synthetic' };
        }).onDragEnd((event: DragEvent) => { this.state = '结果 ' + event.getResult().toString(); })
      Text(this.state).fontSize(14)
    }.width('100%').height('100%').justifyContent(FlexAlign.Center)
  }
}
