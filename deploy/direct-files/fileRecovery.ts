import { ConnectionRecovery } from "../../network/recovery";

// 只恢复文件通道和目录读取。每个设备面板独立维护，不保存或重发操作。
export class FileRecovery {
  private readonly retry: ConnectionRecovery;
  private available = false;
  private established = false;
  private waiting = false;
  private lastDirectory: string | null = null;

  constructor(reconnect: () => void) {
    this.retry = new ConnectionRecovery(() => {
      if (this.waiting && this.available) reconnect();
    });
  }

  get canReconnect() { return this.available; }

  setAvailable(available: boolean) {
    if (this.available === available) return;
    this.available = available;
    if (!this.waiting) return;
    if (available) {
      this.retry.enable();
      this.retry.failed();
    } else {
      this.retry.stop();
    }
  }

  starting() {
    this.waiting = false;
    this.retry.enable();
  }

  connected(initialDirectory: string) {
    this.established = true;
    this.retry.connected();
    // 空字符串代表 Linux 根目录或 Windows 磁盘列表，也是有效的恢复目标。
    return this.lastDirectory ?? initialDirectory;
  }

  confirmDirectory(path: string) {
    this.lastDirectory = path;
  }

  disconnected(retryable: boolean) {
    // 首次打开失败、授权被拒绝或传输结果未确认时保留手动重连入口。
    this.waiting = this.established && retryable;
    if (!this.waiting) this.established = false;
    if (this.waiting && this.available) this.retry.failed();
    else this.retry.stop();
    return this.waiting;
  }
}

export function canRetryFileSession(error: unknown) {
  const status = error instanceof Error && "status" in error ? error.status : undefined;
  return typeof status !== "number" || status === 408 || status === 409 || status === 429 || status >= 500;
}
