/**
 * 文件接收/分发的**按用户独立**状态机与取源优先级。
 *
 * ## 为什么要有独立的状态机
 * 旧实现只有一张以 transfer_id 为键的卡片列表，同一文件对多个在线成员共用一个
 * 「待确认/传输中」状态，重连、历史回放、缓存广播会反复插入卡片（重复弹窗/重复下载）。
 * 这里把状态键改成 `(transfer_id, client_id)`：每个接收者有自己的确认、下载、完成状态，
 * 已完成（`done`/`holder`）的成员不再收到任何 offer 或「是否提供资源」询问。
 *
 * ## 优先级（服务端缓存 vs 用户缓存）
 * 未开服务缓存：只有在线 holder 这一条来源。
 * 开服务缓存：在线且已下载该文件的 holder（P2P）优先于服务器缓存，
 * 因为省一次服务端带宽且延迟更低；没有在线 holder 才回退服务器。
 * 两种情况下「已缓存/已下载」的成员都不再被询问是否提供资源。
 *
 * ## 刻意不做
 * 不持久化状态：房间是会话级的，刷新后由服务端 holders + 本地 OPFS 句柄重建。
 */
import { STORAGE_KEYS } from '@/constants'
import { readPreference, writePreference } from '@/utils/preference-storage'
import type { DirectMember } from '@/types/direct'

export type ReceivePhase =
  | 'pending'
  | 'confirmed'
  | 'declined'
  | 'downloading'
  | 'done'
  | 'holder'

export interface ReceiveState {
  key: string
  transferId: string
  clientId: string
  nickname: string
  phase: ReceivePhase
  bytes: number
  total: number
}

export interface CacheSource {
  transfer_id: string
  file_name?: string
  file_size?: number
  holders?: string[]
  server_cached?: boolean
  download_url?: string
  file_hash?: string
}

export type SourceResolution =
  | { kind: 'peer'; holderId: string }
  | { kind: 'server' }
  | { kind: 'none' }

export function receiveKey(transferId: string, clientId: string): string {
  return `${transferId}::${clientId}`
}

/**
 * 取源决策：在线且已下载的成员优先，其次服务器缓存。
 * `members` 是当前在线快照；`myId` 是自己（不能向自己借）。
 */
export function resolveSource(
  cf: CacheSource,
  members: DirectMember[],
  myId: string
): SourceResolution {
  const onlineIds = new Set(members.map((m) => m.client_id))
  const holders = (cf.holders || []).filter((h) => h && h !== myId && onlineIds.has(h))
  if (holders.length > 0) return { kind: 'peer', holderId: holders[0] }
  if (cf.server_cached || cf.download_url) return { kind: 'server' }
  return { kind: 'none' }
}

/**
 * 后进用户提示下载的本地偏好开关。默认静默：进房不主动弹窗，已有文件只在缓存列表里
 * 等着用户自己点。需要弹窗提醒的访客可在房间顶部把「静默」切成「提示下载」。
 * 只有显式存过 '1' 才开启，这样已手动设置过的浏览器不会被默认值覆盖。
 */
export function readPromptLateDownload(): boolean {
  return readPreference(STORAGE_KEYS.DIRECT_PROMPT_LATE_DOWNLOAD, '0') === '1'
}

export function writePromptLateDownload(enabled: boolean): void {
  writePreference(STORAGE_KEYS.DIRECT_PROMPT_LATE_DOWNLOAD, enabled ? '1' : '0')
}

export function createReceiveFlow() {
  const states = new Map<string, ReceiveState>()
  /** 已弹过确认/提示的 key：避免重连、历史回放、广播造成重复弹窗 */
  const prompted = new Set<string>()
  /** 已完成下载的 key：避免重复下载 */
  const downloaded = new Set<string>()
  /** 已触发过失败回退的 key：避免 watch 对历史 failed 条目反复回退 */
  const fallbackHandled = new Set<string>()

  function ensure(
    transferId: string,
    clientId: string,
    nickname = '',
    total = 0
  ): ReceiveState {
    const key = receiveKey(transferId, clientId)
    let s = states.get(key)
    if (!s) {
      s = { key, transferId, clientId, nickname, phase: 'pending', bytes: 0, total }
      states.set(key, s)
    } else if (total > 0) {
      s.total = total
    }
    return s
  }

  function get(transferId: string, clientId: string): ReceiveState | undefined {
    return states.get(receiveKey(transferId, clientId))
  }

  function setPhase(transferId: string, clientId: string, phase: ReceivePhase): void {
    const s = ensure(transferId, clientId)
    // 终态不可回退：done/holder 之后不能被重连时的 pending 覆盖
    if ((s.phase === 'done' || s.phase === 'holder') && phase === 'pending') return
    s.phase = phase
    if (phase === 'done' || phase === 'holder') downloaded.add(s.key)
  }

  function setProgress(transferId: string, clientId: string, bytes: number): void {
    const s = ensure(transferId, clientId)
    if (bytes >= s.bytes) s.bytes = bytes
  }

  const isDone = (transferId: string, clientId: string): boolean =>
    downloaded.has(receiveKey(transferId, clientId))

  const hasPrompted = (key: string): boolean => prompted.has(key)
  const markPrompted = (key: string): void => { prompted.add(key) }
  const hasFallback = (key: string): boolean => fallbackHandled.has(key)
  const markFallback = (key: string): void => { fallbackHandled.add(key) }

  /** 房间切换/离开时清空，避免把上个房间的状态带进来 */
  function reset(): void {
    states.clear()
    prompted.clear()
    downloaded.clear()
    fallbackHandled.clear()
  }

  return {
    states,
    ensure,
    get,
    setPhase,
    setProgress,
    isDone,
    hasPrompted,
    markPrompted,
    hasFallback,
    markFallback,
    reset,
  }
}

export type ReceiveFlow = ReturnType<typeof createReceiveFlow>
