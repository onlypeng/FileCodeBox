/**
 * 后台管理视角的数据模型（审计日志条目、房间缓存文件条目）。
 *
 * 这些类型原本定义在各自 service 文件里，但后台列表视图也要用它们声明 ref 的
 * 元素类型。若让视图从 `@/services` 导入，就会破坏"视图不直接依赖 services"
 * 的架构边界，因此把纯数据结构下沉到 types 层，service 与视图都从这里导入。
 *
 * 所有字段都是**后端原样下发**：审计的 action/result 用字符串而非枚举，因为
 * 审计动作会持续新增，收敛成联合类型会让旧数据无法反序列化。
 */

/** 审计日志条目（对应后端 GET /admin/audit 的 items） */
export interface AuditLogItem {
  id: number
  action: string
  target_type: string
  target_id: string
  result: string
  detail: string
  ip: string
  actor: string
  created_at: string | null
}

export interface AuditLogResponse {
  total: number
  page: number
  size: number
  items: AuditLogItem[]
}

/** 后台视角的房间缓存文件条目 */
export interface AdminRoomCacheFile {
  id: number
  transfer_id: string
  file_name: string
  file_size: number
  uploader_name: string
  /** 是否已落盘到服务器磁盘（可强制清理以释放空间） */
  server_cached: boolean
  expires_at: string | null
  cached_at: string | null
  /** 带短期签名的下载直链（仅落盘文件有） */
  download_url: string
}

export interface AdminRoomCacheFilesResponse {
  room_code: string
  files: AdminRoomCacheFile[]
}
