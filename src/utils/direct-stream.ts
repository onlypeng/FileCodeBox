/**
 * 房间文件「边接收边落盘」的流式工具。
 *
 * ## 为什么单独抽出来
 * 旧的服务器缓存下载是 `await resp.blob()`：整文件进内存后再写 OPFS、再 saveAs，
 * 大文件会同时占三份内存。这里用 `Response.body.getReader()` 按网络分片直接写
 * OPFS WritableStream，任何时刻内存里只有当前一个 chunk；完成后用
 * `FileSystemFileHandle.getFile()` 得到的 File（磁盘引用，不是内容副本）触发下载。
 *
 * ## 刻意不做
 * 不调用 showSaveFilePicker：它需要用户手势且只有 Chromium 支持。本实现统一落
 * OPFS（源私有文件系统），接收完成后再触发一次浏览器下载，兼容性最好。
 * OPFS 不可用时返回 null，由调用方决定降级路径（绝不悄悄整文件读进内存）。
 */
/** 文件名净化：与 directStore 的 OPFS 键口径保持一致，避免路径分隔符越出目录 */
function sanitizeFileName(name: string): string {
  return name.replace(/[\\/:*?"<>|]/g, '_')
}

/** OPFS 是否可用（安全上下文 + 现代浏览器） */
export function supportsOpfs(): boolean {
  return (
    typeof navigator !== 'undefined' &&
    !!navigator.storage &&
    typeof (navigator.storage as unknown as { getDirectory?: unknown }).getDirectory === 'function'
  )
}

function holdName(transferId: string, fileName: string): string {
  return `${transferId}_${sanitizeFileName(fileName || 'file')}`.slice(0, 120)
}

export interface StreamResult {
  handle: FileSystemFileHandle
  bytes: number
}

/**
 * 把 HTTP 响应流直接写入 OPFS，逐片上报进度。
 * 返回文件句柄；调用方负责把句柄登记为供源并触发下载。
 */
export async function streamResponseToOpfs(
  resp: Response,
  transferId: string,
  fileName: string,
  onProgress?: (bytes: number) => void
): Promise<StreamResult | null> {
  if (!supportsOpfs()) return null
  const body = resp.body
  if (!body) return null
  const dir = await navigator.storage.getDirectory()
  const handle = await dir.getFileHandle(holdName(transferId, fileName), { create: true })
  const writer = await handle.createWritable()
  let bytes = 0
  try {
    const reader = body.getReader()
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      if (value && value.byteLength > 0) {
        await writer.write(value)
        bytes += value.byteLength
        onProgress?.(bytes)
      }
    }
    await writer.close()
    return { handle, bytes }
  } catch (err) {
    writer.abort().catch(() => {})
    throw err
  }
}

/** 把已持有的 OPFS 句柄触发为一次浏览器下载（File 是磁盘引用，不整文件入内存） */
export async function fileFromOpfs(handle: FileSystemFileHandle): Promise<File> {
  return handle.getFile()
}
