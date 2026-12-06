/**
 * 后台系统设置页的配置读写：本地缓存打底、远端拉取覆盖、失败时回落本地。
 * 敏感凭据（各存储后端口令/密钥）加载后统一置空且不回显，保存时空值表示"不修改"，
 * 避免把密码哈希或 '******' 占位符原样提交回去覆盖真实值。
 *
 * 边界：离线或接口失败时不弹错误，直接用本地缓存继续可用；文件体积在表单里拆成
 * "数值 + 单位"两个 ref，提交时再换算回字节，不与后端单位耦合。
 */
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { ConfigService } from '@/services'
import { useAlertStore } from '@/stores/alertStore'
import { useConfigStore } from '@/stores/configStore'
import type { ConfigState } from '@/types'
import { DEFAULT_CONFIG_STATE, readStoredConfig } from '@/utils/config-storage'
import { getErrorMessage } from '@/utils/common'
import {
  buildConfigSubmitPayload,
  bytesToFileSizeForm,
  type FileSizeUnit
} from '@/utils/config-form'

type ConfigFlagKey = 'enableChunk' | 's3_proxy' | 'openUpload' | 'directRelayEnabled' | 'onedrive_proxy' | 'showAdminEntry' | 'fileMagicCheck' | 'mcpRequireToken' | 'mcpEnabled' | 'mcpAllowShare' | 'mcpAllowCollection' | 'mcpAllowRoom'

// 敏感字段：不向表单回显真实值，加载后置空（保存时空值表示不修改）
// 注意：仅包含 ConfigState 中存在的字段
const SENSITIVE_CONFIG_KEYS = [
  'admin_token',
  's3_secret_access_key',
  's3_access_key_id',
  'aws_session_token',
  'webdav_password',
  'onedrive_password'
] as const

function sanitizeRemoteConfig(detail: ConfigState): ConfigState {
  const result: ConfigState = { ...detail }
  for (const key of SENSITIVE_CONFIG_KEYS) {
    result[key] = ''
  }
  return result
}

export function useSystemConfig() {
  const alertStore = useAlertStore()
  const configStore = useConfigStore()
  const { t } = useI18n()
  
  // 状态管理
  const config = ref<ConfigState>({ ...DEFAULT_CONFIG_STATE })
  const isLoading = ref(false)
  const fileSize = ref(1)
  const sizeUnit = ref<FileSizeUnit>('MB')
  
  // 从本地存储获取配置
  const getStoredConfig = (): ConfigState | null => {
    return readStoredConfig<ConfigState>()
  }
  
  // 保存配置到本地存储
  const saveConfigToStorage = (configData: ConfigState) => {
    configStore.updateConfig(configData)
  }
  
  // 获取系统配置
  const fetchConfig = async (): Promise<ConfigState | null> => {
    try {
      isLoading.value = true
      
      const response = await ConfigService.getConfig()
      
      if (response.code === 200 && response.detail) {
        // 密码/敏感凭据不回显：'******' 占位符与密码哈希均置空，保存时空值表示不修改
        config.value = { ...DEFAULT_CONFIG_STATE, ...sanitizeRemoteConfig(response.detail) }
        const notifyMessage = configStore.applyRemoteConfig(config.value)
        if (notifyMessage) {
          alertStore.showAlert(notifyMessage, 'success')
        }
        
        return config.value
      } else {
        throw new Error(response.message || '获取配置失败')
      }
    } catch (error) {
      // 如果网络请求失败，尝试使用本地存储的配置
      const storedConfig = getStoredConfig()
      if (storedConfig) {
        // 本地缓存写的是 toPublicConfig() 公共投影，不含后台专有字段
        // （s3/webdav/onedrive 凭据、admin_token 等）。直接赋给完整 ConfigState
        // 会让这些字段变 undefined，表单显示空值且一保存就把空值回传覆盖服务端。
        // 与成功分支同口径：用默认值补齐，再置空敏感字段。
        config.value = { ...DEFAULT_CONFIG_STATE, ...sanitizeRemoteConfig(storedConfig) }
        return config.value
      }
      
      alertStore.showAlert(getErrorMessage(error, t('manage.systemSettings.getConfigFailed')), 'error')
      return null
    } finally {
      isLoading.value = false
    }
  }
  
  // 更新系统配置
  const updateConfig = async (newConfig: Partial<ConfigState>): Promise<boolean> => {
    try {
      isLoading.value = true
      
      const response = await ConfigService.updateConfig(newConfig)
      
      if (response.code === 200) {
        config.value = { ...config.value, ...newConfig }
        saveConfigToStorage(config.value)
        // 后端会如实回传「保存了但不会立刻 / 根本不生效」的提示（启动期参数、
        // dist 部署下的 themesSelect 等），不能只弹一句"保存成功"就完事。
        const hints = ((response.detail as unknown) as { hints?: string[] } | null)?.hints || []
        alertStore.showAlert(
          t('manage.systemSettings.saveSuccess') + (hints.length ? '\n' + hints.join('\n') : ''),
          'success'
        )
        return true
      } else {
        throw new Error(response.message || t('manage.systemSettings.saveFailed'))
      }
    } catch (error) {
      alertStore.showAlert(getErrorMessage(error, t('manage.systemSettings.saveFailed')), 'error')
      return false
    } finally {
      isLoading.value = false
    }
  }

  /** 生成 MCP 独立接入口令（明文仅本次返回，服务端只存哈希） */
  const generateMcpToken = () => ConfigService.generateMcpToken()

  /** 撤销 MCP 独立接入口令（所有已分发 Bearer Token 立即失效） */
  const revokeMcpToken = () => ConfigService.revokeMcpToken()

  const toggleConfigFlag = (key: ConfigFlagKey) => {
    config.value[key] = config.value[key] === 1 ? 0 : 1
  }

  const syncConfigForm = (nextConfig: ConfigState) => {
    const sizeForm = bytesToFileSizeForm(nextConfig.uploadSize)
    fileSize.value = sizeForm.value
    sizeUnit.value = sizeForm.unit
  }

  const refreshConfig = async () => {
    const latestConfig = await fetchConfig()
    if (latestConfig) {
      syncConfigForm(latestConfig)
    }
  }

  const submitConfig = () =>
    updateConfig(
      buildConfigSubmitPayload(
        config.value,
        { value: fileSize.value, unit: sizeUnit.value }
      )
    )
  
  // 初始化配置
  const initConfig = async () => {
    // 先尝试从本地存储加载
    const storedConfig = getStoredConfig()
    if (storedConfig) {
      config.value = storedConfig
    }
    
    // 然后从服务器获取最新配置
    await fetchConfig()
  }
  
  // 计算属性
  const maxFileSizeMB = computed(() => {
    return Math.round(config.value.uploadSize / 1024 / 1024)
  })
  
  const isConfigLoaded = computed(() => {
    return config.value.name !== DEFAULT_CONFIG_STATE.name || !isLoading.value
  })
  
  return {
    // 状态
    config,
    isLoading,
    fileSize,
    sizeUnit,

    // 计算属性
    maxFileSizeMB,
    isConfigLoaded,
    
    // 方法
    fetchConfig,
    updateConfig,
    refreshConfig,
    submitConfig,
    toggleConfigFlag,
    generateMcpToken,
    revokeMcpToken,
    initConfig,
    getStoredConfig,
    saveConfigToStorage
  }
}
