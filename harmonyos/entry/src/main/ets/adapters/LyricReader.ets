import { util, xml } from '@kit.ArkTS';
import { stampFor } from '../core/Lyrics';

// Same all-lines-or-plain fallback as the two desktop music_matching.apple_ttml helpers.
export function ttml(text: string): string {
  if (!text.trim() || text.includes('<!')) throw new Error('不支持带声明的 TTML');
  const bytes = new util.TextEncoder().encodeInto(text);
  const reader = new xml.XmlPullParser(bytes.buffer as ArrayBuffer, 'UTF-8');
  let inside = false;
  let begin = '';
  let current = '';
  const plain: string[] = [];
  const timed: string[] = [];
  const options: xml.ParseOptions = {
    supportDoctype: false,
    ignoreNameSpace: true,
    attributeWithTagCallbackFunction: (tag: string, key: string, value: string): boolean => {
      if (tag.split(':').pop() === 'p' && key === 'begin') begin = value;
      return true;
    },
    tokenValueCallbackFunction: (event: xml.EventType, info: xml.ParseInfo): boolean => {
      if (event === xml.EventType.START_TAG && info.getName().split(':').pop() === 'p') {
        inside = true;
        current = '';
      } else if (inside && (event === xml.EventType.TEXT || event === xml.EventType.ENTITY_REFERENCE ||
        event === xml.EventType.WHITESPACE)) {
        current += info.getText();
      } else if (inside && event === xml.EventType.END_TAG && info.getName().split(':').pop() === 'p') {
        const line = current.trim();
        if (line) {
          plain.push(line);
          const stamp = stampFor(begin);
          if (stamp.length) timed.push(stamp + line);
        }
        begin = '';
        inside = false;
      }
      return true;
    }
  };
  reader.parseXml(options);
  if (!plain.length) throw new Error('TTML 没有可用歌词');
  return (plain.length === timed.length ? timed : plain).join('\n');
}
