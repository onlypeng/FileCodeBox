/**
 * 后台统一管理 composable
 * 封装文件/收件箱/房间的后台管理服务调用，供管理视图使用，避免视图直接依赖 services
 */
import { FileService, CollectionService, RoomService, LocalFileService, AuditService } from '@/services'

export function useUnifiedAdmin() {
  /** 后台文件列表 */
  const getAdminFileList = (params: { page: number; size: number; keyword?: string; status?: string; health?: string }) =>
    FileService.getAdminFileList(params)

  /** 后台文件健康度汇总（统计条） */
  const getAdminFileSummary = () => FileService.getAdminFileSummary()

  /** 列表视图预设：列出 / 保存 / 删除 */
  const getFileViewPresets = () => FileService.getFileViewPresets()
  const saveFileViewPreset = (payload: { id?: string; name: string; filters: Record<string, string> }) =>
    FileService.saveFileViewPreset(payload)
  const deleteFileViewPreset = (id: string) => FileService.deleteFileViewPreset(id)

  /** 本地文件（data/local）：浏览 / 变成分享 / 删除 */
  const listLocalFiles = (path = '') => LocalFileService.list(path)
  const shareLocalFile = (payload: { filename: string; expire_style: string; expire_value: number; remark?: string }) =>
    LocalFileService.share(payload)
  const deleteLocalFile = (filename: string) => LocalFileService.remove(filename)

  /** 后台单文件详情（含完整文本内容） */
  const getAdminFileDetail = (id: number) => FileService.getAdminFileDetail(id)

  /** 后台删除文件 */
  const deleteAdminFile = (id: number) => FileService.deleteAdminFile(id)

  /** 后台收件箱列表（`health` 为健康度筛选） */
  const getAdminCollectionList = (params: { page: number; size: number; keyword?: string; status?: string; health?: string }) =>
    CollectionService.getAdminCollectionList(params)

  /** 收件箱健康度汇总（统计条） */
  const getAdminCollectionSummary = () => CollectionService.getAdminCollectionSummary()

  /** 收件箱视图预设：列出 / 保存 / 删除 */
  const getCollectionViewPresets = () => CollectionService.getCollectionViewPresets()
  const saveCollectionViewPreset = (payload: { id?: string; name: string; filters: Record<string, string> }) =>
    CollectionService.saveCollectionViewPreset(payload)
  const deleteCollectionViewPreset = (id: string) => CollectionService.deleteCollectionViewPreset(id)

  /** 后台收件箱文件列表 */
  const getAdminCollectionFiles = (collectionId: number) =>
    CollectionService.getAdminCollectionFiles(collectionId)

  /** 后台删除收件箱 */
  const deleteCollection = (collectionId: number) => CollectionService.deleteCollection(collectionId)

  /** 后台统一房间列表（临时房间房间；`health` 为健康度筛选） */
  const getAdminRoomList = (params: { page: number; size: number; keyword?: string; status?: string; health?: string }) =>
    RoomService.getAdminRoomList(params)

  /** 房间健康度汇总（统计条） */
  const getAdminRoomSummary = () => RoomService.getAdminRoomSummary()

  /** 房间视图预设：列出 / 保存 / 删除 */
  const getRoomViewPresets = () => RoomService.getRoomViewPresets()
  const saveRoomViewPreset = (payload: { id?: string; name: string; filters: Record<string, string> }) =>
    RoomService.saveRoomViewPreset(payload)
  const deleteRoomViewPreset = (id: string) => RoomService.deleteRoomViewPreset(id)

  /** 后台删除房间 */
  const deleteAdminRoom = (roomId: number) => RoomService.deleteAdminRoom(roomId)

  /** 后台延长文件过期 */
  const extendAdminFile = (id: number, expireStyle: string, expireValue: number) =>
    FileService.extendAdminFile(id, expireStyle, expireValue)

  /** 后台修改文件备注 */
  const updateAdminFile = (id: number, remark: string) => FileService.updateAdminFile(id, remark)

  /** 后台保存文件过期（按当前时间重设） */
  const saveAdminFileExpire = (id: number, expireStyle: string, expireValue: number) =>
    FileService.saveAdminFileExpire(id, expireStyle, expireValue)

  /** 后台延长收件箱过期（target=manage/deliver/retrieve） */
  const extendAdminCollection = (collectionId: number, expireStyle: string, expireValue: number, target: string) =>
    CollectionService.extendAdminCollection(collectionId, expireStyle, expireValue, target)

  /** 后台保存收件箱过期（target=manage/deliver/retrieve） */
  const saveAdminCollectionExpire = (collectionId: number, expireStyle: string, expireValue: number, target: string) =>
    CollectionService.saveAdminCollectionExpire(collectionId, expireStyle, expireValue, target)

  /** 后台延长房间过期 */
  const extendAdminRoom = (roomId: number, expireStyle: string, expireValue: number) =>
    RoomService.extendAdminRoom(roomId, expireStyle, expireValue)

  /** 后台修改房间设置（人员上限 / 保存消息 / 文件缓存） */
  const updateAdminRoom = (roomId: number, data: {
    max_members?: number
    save_messages?: number
    cache_enabled?: number
  }) => RoomService.updateAdminRoom(roomId, data)

  /** 后台保存房间过期（按当前时间重设） */
  const saveAdminRoomExpire = (roomId: number, expireStyle: string, expireValue: number) =>
    RoomService.saveAdminRoomExpire(roomId, expireStyle, expireValue)

  /** 后台审计日志查询（按时间倒序） */
  const listAuditLogs = (params: {
    page: number
    size: number
    action?: string
    target_id?: string
    result?: string
  }) => AuditService.list(params)

  /** 后台查看指定房间的缓存文件 */
  const getAdminRoomCacheFiles = (roomId: number) => RoomService.getAdminRoomCacheFiles(roomId)

  /** 后台强制删除任意房间缓存文件 */
  const deleteAdminRoomCacheFile = (fileId: number) => RoomService.deleteAdminRoomCacheFile(fileId)

  return {
    getAdminFileList,
    getAdminFileSummary,
    getFileViewPresets,
    saveFileViewPreset,
    deleteFileViewPreset,
    listLocalFiles,
    shareLocalFile,
    deleteLocalFile,
    getAdminFileDetail,
    deleteAdminFile,
    getAdminCollectionList,
    getAdminCollectionSummary,
    getCollectionViewPresets,
    saveCollectionViewPreset,
    deleteCollectionViewPreset,
    getAdminCollectionFiles,
    deleteCollection,
    getAdminRoomList,
    getAdminRoomSummary,
    getRoomViewPresets,
    saveRoomViewPreset,
    deleteRoomViewPreset,
    deleteAdminRoom,
    extendAdminFile,
    updateAdminFile,
    saveAdminFileExpire,
    extendAdminCollection,
    saveAdminCollectionExpire,
    extendAdminRoom,
    updateAdminRoom,
    saveAdminRoomExpire,
    listAuditLogs,
    getAdminRoomCacheFiles,
    deleteAdminRoomCacheFile,
  }
}
