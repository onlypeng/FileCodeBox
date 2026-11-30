/**
 * 本地文件（`<data>/local`）管理：浏览 / 变成分享 / 删除。
 *
 * ## 为什么单独一个 service
 * 它操作的对象不是"分享记录"而是**磁盘上的文件**，生命周期与 FileCodes 完全
 * 独立（分享是复制出来的实体）。混进 `FileService` 会让"删这个 id"与
 * "删这个文件"两种破坏性操作看起来像同一件事。
 *
 * ## 路径约定
 * 所有路径都是**相对 local 根目录**的 `a/b/c`，不带前导斜杠。绝对路径由服务端
 * 拼接，客户端无法指定根目录之外的文件。
 */
import api from './client'
import type { ApiResponse } from '@/types'

export interface LocalFileItem {
  name: string
  /** 相对 local 根的路径（目录与文件都有） */
  path: string
  type: 'dir' | 'file'
  /** 目录为 null */
  size: number | null
  ctime: string | null
}

export interface LocalFileList {
  root: string
  path: string
  /** 上一级目录（已在根目录时为空串） */
  parent: string
  /** 条目超过上限被截断 —— 只列了前 N 条 */
  truncated: boolean
  items: LocalFileItem[]
}

export class LocalFileService {
  static async list(path = ''): Promise<ApiResponse<LocalFileList>> {
    return api.get('/admin/local/lists', { params: { path } })
  }

  /**
   * 把本地文件变成一个分享。
   *
   * 服务端优先硬链接、跨盘才复制，因此**不会**因为"文件很大"就拒绝；
   * 返回的 `mode` 只说明用了哪种方式，不影响使用。
   */
  static async share(payload: {
    filename: string
    expire_style: string
    expire_value: number
    remark?: string
  }): Promise<ApiResponse<{ id: number; code: string; name: string; path: string; mode: string }>> {
    return api.post('/admin/local/share', payload)
  }

  /** 删除本地文件（id 走请求体）。仍被分享引用时服务端返回 409。 */
  static async remove(filename: string): Promise<ApiResponse> {
    return api.delete('/admin/local/delete', { data: { filename } })
  }
}
