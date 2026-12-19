import { archiveCounts, archiveQuery } from '../core/Archive';
import { Reference, ServiceItem, ServicePage } from '../core/Catalog';
import { DownloadSource, RemoteTask } from './AMDLClient';

export interface IndexedFile {
  song: ServiceItem;
  sha: string;
}

// With a local index the HAP owns the queue. Both local files and static
// HTTPS objects share the same checks, controls and catalogue semantics.
export abstract class IndexedSource implements DownloadSource {
  protected closed: boolean = false;
  protected songs: ServiceItem[] = [];

  get active(): boolean { return !this.closed && this.songs.length > 0; }

  close(): void {
    this.closed = true;
    this.songs = [];
  }

  protected abstract lookup(id: string): IndexedFile;
  abstract block(task: RemoteTask, offset: number): Promise<ArrayBuffer>;

  async create(file: ServiceItem, key: string): Promise<RemoteTask> {
    const src = this.lookup(file.asset_id);
    return {
      task_id: key.replace(/-/g, '').toLowerCase(), asset_id: file.asset_id, state: 'ready', size_bytes: file.bytes,
      prepared: file.bytes, sent: 0, sha256: src.sha, problem: ''
    };
  }

  async disconnect(): Promise<void> { this.close(); }

  async query(term: string, links: Reference[], kind: string, format: string, offset: number): Promise<ServicePage> {
    return archiveQuery(this.songs, term, links, kind, format, offset);
  }

  async availability(links: Reference[]): Promise<number[]> {
    return archiveCounts(this.songs, links);
  }

  async command(file: ServiceItem, task: RemoteTask, action: string): Promise<RemoteTask> {
    const src = this.lookup(file.asset_id);
    if (task.asset_id !== file.asset_id || task.sha256 !== src.sha) throw new Error('成品记录已变化');
    if (action === 'pause' && task.state === 'ready') task.state = 'paused';
    else if (action === 'resume' && task.state === 'paused') task.state = 'ready';
    else if (action === 'cancel') task.state = 'canceled';
    else if (action === 'verify' && task.sent === task.size_bytes) task.state = 'completed';
    else if (action !== 'progress') throw new Error('文件暂时无法继续读取，请重新核对来源');
    return task;
  }
}
