/**
 * 后台审计日志查询。
 *
 * 条目类型（`AuditLogItem` / `AuditLogResponse`）放在 `@/types/admin` 供视图
 * 声明列表 ref 时用；这里 re-export 保持 `@/services` 的既有对外导出不变。
 *
 * 所有字段都是**后端原样下发**：`action` / `result` 用字符串而非枚举，
 * 因为审计动作会持续新增，收敛成联合类型会让旧数据无法反序列化。
 */
import api from './client'
import type { ApiResponse } from '@/types'
import type { AuditLogResponse } from '@/types/admin'

export type { AuditLogItem, AuditLogResponse } from '@/types/admin'

export class AuditService {
  /** 后台：审计日志查询（按时间倒序） */
  static async list(params: {
    page: number
    size: number
    action?: string
    target_id?: string
    result?: string
  }): Promise<ApiResponse<AuditLogResponse>> {
    return api.get('/admin/audit', { params })
  }
}
