/**
 * 后台"统一房间管理"列表所需的类型。
 *
 * ## 取舍
 * 这里只有**列表/管理视角**的房间模型，房间内部的实时协议类型一律放在 `direct.ts`：
 * 管理列表是分页、蛇形、含过期派生字段的形状；实时协议则是 WS 帧、扁平、高频。
 * 两者混在一个文件会让每次改 WS 协议都要顾虑后台列表。
 *
 * `displayCreatedAt` / `displayExpiredAt` 是**前端注入**的展示字段（原始值可能为
 * null 或 UTC），刻意加 `display` 前缀以区别于后端下发的真值 —— 排序、筛选必须
 * 用原始字段，展示才用这里。
 */

// 后台统一房间管理类型定义（临时房间房间）

import type { HealthSeverity } from './file'

/** 后台管理-统一房间列表项 */
export interface AdminRoomItem {
  id: number
  room_code: string
  title: string
  max_members: number
  online_count: number
  is_expired: boolean
  expire_style: string
  expire_value: number
  expired_at: string | null
  created_at: string | null
  /** 次数模式剩余次数（-1 表示非次数模式） */
  expired_count?: number
  /** 保存聊天消息/文件元信息到服务器（随房间过期删除） */
  save_messages: boolean
  /** 启用房间文件缓存（已接收成员作为多源转发） */
  cache_enabled: boolean
  /** 已保存的房间消息数 */
  message_count?: number
  /** 房间缓存文件数 */
  cached_count?: number
  /** 房间类型（direct 等）；详情页展示用 */
  mode?: string
  /** 创建者 IP（后台治理用，列表不展示） */
  creator_ip?: string
  /** 由后端给出的生命周期状态（前端不再本地判定过期） */
  status?: 'active' | 'expired'
  /** 健康度状态：互斥，对应后端 `_derive_room_health` 的 state */
  health_state?: AdminRoomHealthState
  /** 健康等级，决定徽章颜色 */
  health_severity?: HealthSeverity
  /** 需要关注的具体原因（可多个） */
  health_reasons?: AdminRoomHealthReason[]
  /** 前端展示：创建时间 */
  displayCreatedAt?: string
  /** 前端展示：过期时间 */
  displayExpiredAt?: string
}

/** 房间的生命周期状态：互斥 */
export type AdminRoomHealthState = 'active' | 'expired' | 'permanent'

/** 房间健康度原因：可同时命中多个 */
export type AdminRoomHealthReason =
  | 'expired'
  | 'expires_soon'
  | 'exhausting'
  | 'permanent'
  /** 建了房间但从没用过（超过一天无消息、无缓存），只进徽章不进筛选 */
  | 'empty'

/** 房间健康度筛选值，必须与后端 `ROOM_HEALTH_FILTERS` 一致 */
export type AdminRoomHealthFilter =
  | 'all'
  | 'attention'
  | 'danger'
  | 'warning'
  | 'expired'
  | 'expires_soon'
  | 'exhausting'
  | 'permanent'
  | 'healthy'

/** 房间健康度汇总（统计条用，全站口径） */
export interface AdminRoomHealthSummary {
  total: number
  active_count: number
  expired_count: number
  total_messages: number
  total_cached: number
  /** 有消息或缓存落库的房间数（"会留下痕迹"的房间） */
  persisting_count: number
  health_attention_count: number
  health_danger_count: number
  health_warning_count: number
  health_info_count: number
  healthy_count: number
  permanent_count: number
  expiring_soon_count: number
  exhausting_count: number
  empty_count: number
}

export interface AdminRoomListResponse {
  page: number
  size: number
  data: AdminRoomItem[]
  total: number
}
