import { util } from '@kit.ArkTS';
import { fileIo as fs, hash } from '@kit.CoreFileKit';
import probe from 'libprobe_io.so';
import { BLOCK, Client, Job } from './Client';

export function delay(ms: number): Promise<void> {
  return new Promise<void>((done: () => void) => { setTimeout(done, ms); });
}

export async function readBlock(fd: number, size: number): Promise<ArrayBuffer> {
  const data = new Uint8Array(size);
  let pos = 0;
  while (pos < size) {
    const piece = new ArrayBuffer(size - pos);
    let read = 0;
    try {
      read = await fs.read(fd, piece);
    } catch (_) {
      throw new Error('读取中断，请检查文件和目录');
    }
    if (read <= 0 || read > piece.byteLength) throw new Error('回读长度不符');
    data.set(new Uint8Array(piece, 0, read), pos);
    pos += read;
  }
  return data.buffer as ArrayBuffer;
}

async function writeBlock(fd: number, data: ArrayBuffer): Promise<void> {
  let pos = 0;
  while (pos < data.byteLength) {
    let n = 0;
    try {
      n = await fs.write(fd, pos === 0 ? data : data.slice(pos));
    } catch (_) {
      throw new Error('写入中断，请检查目标介质和可用空间');
    }
    if (n <= 0 || n > data.byteLength - pos) throw new Error('未能写完整个分段');
    pos += n;
  }
}

async function flush(fd: number): Promise<void> {
  try {
    await fs.fsync(fd);
  } catch (_) {
    throw new Error('同步失败，请检查目标介质');
  }
}

// State is scoped to one foreground test session. No URIs, bearer or audio in preferences.
export class Transfer {
  private key: string = util.generateRandomUUID();
  private task?: Job;
  private part: number = -1;
  private output: number = -1;
  private client: Client;
  private path: string;
  private dir: number;
  private seconds: number;
  offset: number = 0;
  stopRequested: boolean = false;
  receiptPending: boolean = false;
  note: string = '';
  name: string = '';

  constructor(client: Client, path: string, dir: number, seconds: number) {
    this.client = client;
    this.path = path;
    this.dir = dir;
    this.seconds = seconds;
  }

  private async checksum(job: Job, part: boolean, target: number): Promise<void> {
    probe.rewind(this.dir, this.path, job.task_id, part, job.size_bytes, target);
    try {
      const sha = hash.createHash('sha256');
      for (let start = 0; start < job.size_bytes; start += BLOCK) {
        const binary = await readBlock(target, Math.min(BLOCK, job.size_bytes - start));
        sha.update(binary);
      }
      if (sha.digest().toLowerCase() !== job.sha256) throw new Error('回读 SHA-256 不一致，未确认收讫');
    } catch (_) {
      throw new Error('文件回读或 SHA-256 校验失败，未确认收讫');
    }
    probe.verify(this.dir, this.path, job.task_id, part, job.size_bytes, target);
  }

  private async copy(job: Job): Promise<void> {
    if (this.output >= 0) throw new Error('上次写入中断，请检查目标文件并结束本次测试');
    await this.checksum(job, true, this.part);
    probe.rewind(this.dir, this.path, job.task_id, true, job.size_bytes, this.part);
    this.output = probe.openNew(this.dir, this.path, job.task_id, false, job.size_bytes);
    this.name = 'MWB-' + job.task_id + '.wav';
    for (let start = 0; start < job.size_bytes; start += BLOCK) {
      probe.verify(this.dir, this.path, job.task_id, false, start, this.output);
      const bytes = await readBlock(this.part, Math.min(BLOCK, job.size_bytes - start));
      await writeBlock(this.output, bytes);
    }
    await flush(this.output);
    // If the receipt is lost, retry verifies the existing output rather than writing a second copy.
    this.receiptPending = true;
  }

  async run(report: (text: string, offset: number, pausable: boolean) => void): Promise<boolean> {
    this.stopRequested = false;
    if (!this.task) this.task = await this.client.submit(this.seconds, this.key);
    if (this.part >= 0 && !this.receiptPending) {
      probe.verify(this.dir, this.path, this.task.task_id, true, this.offset, this.part);
    }
    let job = await this.client.control(this.task);
    for (let i = 0; job.state === 'preparing' && i < 45; ++i) {
      report('正在生成合成音频', 0, false);
      await delay(150);
      job = await this.client.control(job);
    }
    if (job.state === 'paused') job = await this.client.control(job, 'resume');
    if (job.state !== 'ready_for_transfer' && !(this.receiptPending && job.state === 'completed')) {
      throw new Error('任务尚不可交付，稍后再试');
    }
    this.task = job;
    if (!this.receiptPending) {
      if (this.part < 0) {
        this.part = probe.openNew(this.dir, this.path, job.task_id, true, job.size_bytes);
      }
      while (this.offset < job.size_bytes) {
        probe.verify(this.dir, this.path, job.task_id, true, this.offset, this.part);
        if (this.stopRequested) {
          await flush(this.part);
          const response = await this.client.control(job, 'pause');
          if (response.state !== 'paused') throw new Error('本地已暂停，服务端状态待确认');
          report('已暂停 · 保留已写分段', this.offset, false);
          return false;
        }
        report('分段接收中', this.offset, true);
        const bytes = await this.client.block(job, this.offset);
        probe.verify(this.dir, this.path, job.task_id, true, this.offset, this.part);
        await writeBlock(this.part, bytes);
        this.offset += bytes.byteLength;
        probe.verify(this.dir, this.path, job.task_id, true, this.offset, this.part);
        // Keep the synthetic lab observable, even over a fast local loopback.
        if (this.seconds === 180) await delay(65);
      }
      report('校验暂存文件并独占创建副本', this.offset, false);
      await flush(this.part);
      await this.copy(job);
    }
    report('正在回读成品并确认收讫', this.offset, false);
    await this.checksum(job, false, this.output);
    await this.client.ack(job);
    await this.close();
    report('校验通过 · 服务端已确认', job.size_bytes, false);
    return true;
  }

  async pauseRemote(): Promise<void> {
    if (this.task && !this.receiptPending) {
      await this.client.control(this.task, 'pause').catch(() => {});
    }
  }

  async cancel(): Promise<void> {
    if (this.task && !this.receiptPending) {
      const reply = await this.client.control(this.task, 'cancel');
      if (reply.state !== 'canceled') throw new Error('仍未确认取消');
    } else if (!this.task) {
      // The server may have accepted a POST whose reply was lost. Never resubmit under another key.
      throw new Error('提交状态未知，请重试原任务或断开连接');
    }
    await this.close();
  }

  async close(): Promise<void> {
    if (this.name && !this.receiptPending) this.note = '写入曾中断，请手动核对 ' + this.name;
    if (this.part >= 0 && this.task) {
      try {
        probe.discard(this.dir, this.path, this.task.task_id, true, this.offset, this.part);
      } catch (_) {
        this.note += (this.note ? ' · ' : '') + '目录内可能有 .part 文件，请手动核对';
      }
    }
    if (this.part >= 0) await fs.close(this.part).catch(() => {});
    if (this.output >= 0) await fs.close(this.output).catch(() => {});
    this.part = -1;
    this.output = -1;
  }
}
