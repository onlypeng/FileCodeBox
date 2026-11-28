/**
 * 收件箱（投递 / 取件 / 后台管理）接口。
 *
 * ## 三码权限不同，选错方法会越权
 * - `collection_code`（管理码）→ `getManageInfo` / `getStatus` / `updateConfig`
 * - `delivery_code`（投件码）→ `getDeliveryPage`（见 DeliveryService）
 * - `retrieve_code`（取件码）→ `getRetrieveInfo`
 * 三个 getter 返回的职责故意不同，`getRetrieveInfo` 的响应里**没有**管理码，
 * 这是后端的权限收紧，不要为了少写个接口而改用管理码接口去渲染取件页。
 *
 * ## 下载链接不做鉴权校验
 * `getDownloadUrl` 等返回的是**拼接好的地址**（可直接给 `<a href>`），
 * 校验发生在服务端；因此这些链接不应被日志打印或存进 localStorage 长期保存
 * ——它们等价于长期有效的取件凭证。
 */
import api from './client'
import { buildAbsoluteUrl } from '@/utils/share-url'
import type { ApiResponse } from '@/types'
import type {
  CreateCollectionRequest,
  CreateCollectionResponse,
  CollectionManageResponse,
  CollectionRetrieveResponse,
  AdminCollectionItem,
  AdminCollectionHealthSummary,
  CollectionFileItem,
  UpdateCollectionConfigRequest,
  UpdateCollectionConfigResponse,
} from '@/types/collection'
import type { FileViewPreset, FileViewPresetListResponse } from '@/types/file'

export class CollectionService {
  /** 创建收件箱（返回三码） */
  static async create(
    data: CreateCollectionRequest
  ): Promise<ApiResponse<CreateCollectionResponse>> {
    return api.post('/collection/create/', data)
  }

  /** 通过取件码获取收件箱文件列表（只读） */
  static async getRetrieveInfo(
    retrieveCode: string
  ): Promise<ApiResponse<CollectionRetrieveResponse>> {
    return api.get(`/collection/retrieve/${retrieveCode}`)
  }

  /** 获取收件箱管理信息（使用 collection_code） */
  static async getManageInfo(
    collectionCode: string
  ): Promise<ApiResponse<CollectionManageResponse>> {
    return api.get(`/collection/manage/${collectionCode}`)
  }

  /** 通过投件码获取收件箱管理信息 */
  static async getManageInfoByDeliveryCode(
    deliveryCode: string
  ): Promise<ApiResponse<CollectionManageResponse>> {
    return api.get(`/collection/manage-by-delivery/${deliveryCode}`)
  }

  /** 获取收件箱状态（同管理信息） */
  static async getStatus(
    collectionCode: string
  ): Promise<ApiResponse<CollectionManageResponse>> {
    return api.get(`/collection/status/${collectionCode}`)
  }

  /** 下载收件箱中的单个文件（需管理码或取件码校验） */
  static getDownloadUrl(fileId: number, code: string): string {
    return buildAbsoluteUrl(`/collection/download/${fileId}?code=${encodeURIComponent(code)}`)
  }

  /** 下载收件箱所有文件（ZIP） */
  static getZipDownloadUrl(collectionCode: string): string {
    return buildAbsoluteUrl(`/collection/zip/${collectionCode}`)
  }

  /** 删除收件箱中的文件 */
  static async deleteFile(fileId: number, code: string): Promise<ApiResponse> {
    return api.delete(`/collection/delete/${fileId}`, { params: { code } })
  }

  /** 更新收件箱配置 */
  static async updateConfig(
    collectionCode: string,
    data: UpdateCollectionConfigRequest
  ): Promise<ApiResponse<UpdateCollectionConfigResponse>> {
    return api.patch(`/collection/update/${collectionCode}`, data)
  }

  /** 下载多文件分享中的单个文件
   *  key：设有提取口令的分享，取件通过后下发的短期下载 token（普通分享不传） */
  static getMultiFileDownloadUrl(itemId: number, code: string, key?: string): string {
    const suffix = key ? `&key=${encodeURIComponent(key)}` : ''
    return buildAbsoluteUrl(`/share/download/item/${itemId}?code=${code}${suffix}`)
  }

  /** 下载多文件分享的ZIP */
  static getMultiFileZipUrl(code: string, key?: string): string {
    const suffix = key ? `?key=${encodeURIComponent(key)}` : ''
    return buildAbsoluteUrl(`/share/zip/${code}${suffix}`)
  }

  // ============ 后台管理接口 ============

  /** 获取收件箱列表（`health` 为健康度筛选，取值见后端 COLLECTION_HEALTH_FILTERS） */
  static async getAdminCollectionList(params: {
    page: number
    size: number
    keyword?: string
    status?: string
    health?: string
  }): Promise<ApiResponse<{ page: number; size: number; data: AdminCollectionItem[]; total: number }>> {
    return api.get('/admin/collection/list', { params })
  }

  /** 收件箱健康度汇总（全站口径，统计条用；与列表分开避免每页重算） */
  static async getAdminCollectionSummary(): Promise<ApiResponse<AdminCollectionHealthSummary>> {
    return api.get('/admin/collection/summary')
  }

  /** 收件箱列表视图预设：列出全部 */
  static async getCollectionViewPresets(): Promise<ApiResponse<FileViewPresetListResponse>> {
    return api.get('/admin/collection/view-presets')
  }

  /** 保存收件箱视图预设（`id` 为空 = 新建；同名合并） */
  static async saveCollectionViewPreset(payload: {
    id?: string
    name: string
    filters: Record<string, string>
  }): Promise<ApiResponse<FileViewPreset>> {
    return api.patch('/admin/collection/view-presets', payload)
  }

  /** 删除收件箱视图预设（id 走请求体） */
  static async deleteCollectionViewPreset(id: string): Promise<ApiResponse> {
    return api.delete('/admin/collection/view-presets', { data: { id } })
  }

  /** 获取收件箱文件列表 */
  static async getAdminCollectionFiles(collectionId: number): Promise<ApiResponse<CollectionFileItem[]>> {
    return api.get(`/admin/collection/${collectionId}/files`)
  }

  /** 删除收件箱 */
  static async deleteCollection(collectionId: number): Promise<ApiResponse> {
    return api.delete(`/admin/collection/${collectionId}`)
  }

  /** 延长收件箱过期：target=manage/deliver/retrieve */
  static async extendAdminCollection(
    collectionId: number,
    expireStyle: string,
    expireValue: number,
    target: string
  ): Promise<ApiResponse> {
    return api.post(`/admin/collection/${collectionId}/extend`, {
      expire_style: expireStyle,
      expire_value: expireValue,
      target,
    })
  }

  /** 保存收件箱过期（target=manage(整箱)/deliver/retrieve，按当前时间重设） */
  static async saveAdminCollectionExpire(
    collectionId: number,
    expireStyle: string,
    expireValue: number,
    target: string
  ): Promise<ApiResponse> {
    return api.patch(`/admin/collection/${collectionId}/expire`, {
      expire_style: expireStyle,
      expire_value: expireValue,
      target,
    })
  }
}
