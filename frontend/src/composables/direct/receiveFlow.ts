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
 * 状态机本身不持久化：房间是会话级的，刷新后由服务端 holders + 本地 OPFS 句柄重建。
 * 唯一例外是「已弹过后进下载提示」的记录：它描述的是这台浏览器已经为某个文件打扰过
 * 用户一次，属于跨会话事实；只靠内存 Set 会让每次重进房间都重弹。见下方 hasPromptedCacheFile。
 */
import { STORAGE_KEYS } from '@/constants'
import { readJsonPreference, readPreference, writePreference } from '@/utils/preference-storage'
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
 * 等着用户自己点。需要弹窗提醒的访客可在「房间设置」里打开。
 * 只有显式存过 '1' 才开启，这样已手动设置过的浏览器不会被默认值覆盖。
 */
export function readPromptLateDownload(): boolean {
  return readPreference(STORAGE_KEYS.DIRECT_PROMPT_LATE_DOWNLOAD, '0') === '1'
}

export function writePromptLateDownload(enabled: boolean): void {
  writePreference(STORAGE_KEYS.DIRECT_PROMPT_LATE_DOWNLOAD, enabled ? '1' : '0')
}

// ============ 已提醒文件：跨会话去重 ============

/** 记录保留 7 天、最多 300 条；房间缓存文件本身会过期，不必永久留痕。 */
const PROMPTED_TTL_MS = 7 * 24 * 60 * 60 * 1000
const PROMPTED_MAX_ENTRIES = 300
type PromptedRecords = Record<string, number>

/** 房间码 + 文件 ID 组成键：同一文件在不同房间互不干扰，也便于按房间重置。 */
function promptedRecordKey(roomCode: string, transferId: string): string {
  return `${roomCode}::${transferId}`
}

function readPromptedRecords(): PromptedRecords {
  const raw = readJsonPreference<PromptedRecords>(STORAGE_KEYS.DIRECT_PROMPTED_CACHE_FILES, {})
  // 旧格式或用户手改可能写入数组/字符串，当成空记录处理，别让页面白屏
  return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
}

export function hasPromptedCacheFile(roomCode: string, transferId: string): boolean {
  const ts = readPromptedRecords()[promptedRecordKey(roomCode, transferId)]
  return typeof ts === 'number' && Date.now() - ts < PROMPTED_TTL_MS
}

/** 在弹窗前调用：只要提醒过一次就记账，用户点取消也不会在重进房间时被再问一遍。 */
export function markPromptedCacheFile(roomCode: string, transferId: string): void {
  const now = Date.now()
  const records: PromptedRecords = {
    ...readPromptedRecords(),
    [promptedRecordKey(roomCode, transferId)]: now,
  }
  // 每次写入顺带裁剪，避免 localStorage 无界增长
  const kept = Object.entries(records)
    .filter(([, ts]) => typeof ts === 'number' && now - ts < PROMPTED_TTL_MS)
    .sort((a, b) => b[1] - a[1])
    .slice(0, PROMPTED_MAX_ENTRIES)
  writePreference(STORAGE_KEYS.DIRECT_PROMPTED_CACHE_FILES, Object.fromEntries(kept))
}

/** 重置某个房间的提醒记录，供「房间设置 → 重置下载提醒记录」使用。 */
export function clearPromptedCacheFiles(roomCode: string): void {
  const prefix = `${roomCode}::`
  const kept = Object.entries(readPromptedRecords()).filter(([key]) => !key.startsWith(prefix))
  writePreference(STORAGE_KEYS.DIRECT_PROMPTED_CACHE_FILES, Object.fromEntries(kept))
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
  /** 只清「已弹窗」记录，不动下载状态；供设置面板重置提醒时与 localStorage 同步。 */
  const clearPrompted = (): void => { prompted.clear() }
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
    clearPrompted,
    hasFallback,
    markFallback,
    reset,
  }
}

export type ReceiveFlow = ReturnType<typeof createReceiveFlow>
