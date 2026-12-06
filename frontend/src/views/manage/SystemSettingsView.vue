<script setup lang="ts">
/**
 * 系统设置页：把 ConfigState 的众多字段铺成表单，改动经 useSystemConfig 提交。
 *
 * ## 为什么要做字符串桥接
 * 输入框组件只吃字符串，而开关是 0/1 数字、大小是字节数、过期值是数字：
 * 页面用 computed getter/setter 在两端转换，提交时再交回 config-form 换算字节，
 * 避免把 "5" 这类字符串直接写进配置。主题下拉不自己读主题表，而是复用
 * App.vue 注入的注册表与 setTheme，保证与公开页同一套主题定义。
 *
 * ## 刻意不做
 * 不直接改 configStore、不本地缓存配置；任何字段都以 submitConfig 落库为准，
 * 刷新后重新拉取，避免表单里留着一份没提交成功的"假配置"。
 */
import { computed, inject, onMounted, ref, unref, watch, type Component, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  GlobeIcon,
  PaletteIcon,
  DatabaseIcon,
  UploadCloudIcon,
  ShieldIcon,
  ShieldCheckIcon,
  HouseIcon,
  FileIcon,
  InboxIcon,
  Settings2Icon,
  PlusIcon,
  Trash2Icon,
  BotIcon,
  CopyIcon,
  RefreshCwIcon
} from 'lucide-vue-next'
import SettingNumberInput from '@/components/common/SettingNumberInput.vue'
import SettingSwitch from '@/components/common/SettingSwitch.vue'
import FormInput from '@/components/common/FormInput.vue'
import ThemeDropdown from '@/components/common/ThemeDropdown.vue'
import ExpirationSelector from '@/components/common/ExpirationSelector.vue'
import { useSystemConfig, useClipboard } from '@/composables'
import { useAlertStore } from '@/stores/alertStore'
import { buildAbsoluteUrl } from '@/utils/share-url'
import type { ThemeDefinition, ThemeId } from '@/theme'
import HelpTooltip from '@/components/common/HelpTooltip.vue'

const isDarkMode = inject('isDarkMode')
const { t } = useI18n()

// 主题下拉框：注入主题注册表与切换方法（由 App.vue 提供）
const injectedThemeId = inject<Ref<ThemeId> | ThemeId>('themeId', 'light')
const injectedThemes = inject('themes') as ThemeDefinition[]
const setTheme = inject('setTheme') as (id: ThemeId, options?: { persist?: boolean }) => void

const {
  config,
  fileSize,
  sizeUnit,
  isLoading,
  refreshConfig,
  submitConfig,
  toggleConfigFlag,
  updateConfig,
  generateMcpToken: generateTokenRequest,
  revokeMcpToken: revokeTokenRequest
} = useSystemConfig()

/** 当前生效主题（本地优先，其次站点默认） */
const themeId = computed(() => unref(injectedThemeId) ?? 'light')

// ============ 配置分类 Tab ============
//
// 六个分类改为互斥 tab（与统一管理页同款）：一页上百个控件，同时铺开等于没有导航。
// 表单状态由 config 持有而非 DOM，切 tab 不丢已填但未提交的值；保存按钮放在
// tab 面板外，任何一组里改完都能直接提交。
type SettingGroupKey = 'siteInfo' | 'themeAdmin' | 'storage' | 'uploadShare' | 'accessProtect' | 'mcp'
const activeGroup = ref<SettingGroupKey>('siteInfo')
const settingTabs: Array<{ key: SettingGroupKey; icon: Component; labelKey: string }> = [
  { key: 'siteInfo', icon: GlobeIcon, labelKey: 'manage.settings.group.siteInfo' },
  { key: 'themeAdmin', icon: PaletteIcon, labelKey: 'manage.settings.group.themeAdmin' },
  { key: 'storage', icon: DatabaseIcon, labelKey: 'manage.settings.group.storage' },
  { key: 'uploadShare', icon: UploadCloudIcon, labelKey: 'manage.settings.group.uploadShare' },
  { key: 'accessProtect', icon: ShieldIcon, labelKey: 'manage.settings.group.accessProtect' },
  { key: 'mcp', icon: BotIcon, labelKey: 'manage.settings.group.mcp' },
]

// ============ MCP 独立口令：明文只回一次 ============
const alertStore = useAlertStore()
const { copy } = useClipboard()
const mcpTokenBusy = ref(false)
/** 刚生成、尚未被用户保存的明文；刷新页面即消失（服务端只存哈希） */
const mcpPlainToken = ref('')
const mcpTokenConfigured = computed(() => {
  const v = config.value.mcpAccessTokenHash
  return Boolean(v && v !== '******')
})

const generateMcpToken = async () => {
  mcpTokenBusy.value = true
  try {
    const resp = await generateTokenRequest()
    mcpPlainToken.value = resp.detail?.token || ''
    // 生成后本地标记为"已配置"，保存表单时哈希占位符会被服务端忽略
    config.value.mcpAccessTokenHash = '******'
    alertStore.showAlert(t('manage.settings.mcpTokenGenerated'), 'success')
  } catch (error: any) {
    alertStore.showAlert(error?.response?.data?.detail || t('common.unknownError'), 'error')
  } finally {
    mcpTokenBusy.value = false
  }
}

const revokeMcpToken = async () => {
  mcpTokenBusy.value = true
  try {
    await revokeTokenRequest()
    mcpPlainToken.value = ''
    config.value.mcpAccessTokenHash = ''
    alertStore.showAlert(t('manage.settings.mcpTokenRevoked'), 'success')
  } catch (error: any) {
    alertStore.showAlert(error?.response?.data?.detail || t('common.unknownError'), 'error')
  } finally {
    mcpTokenBusy.value = false
  }
}

const copyMcpToken = async () => {
  if (mcpPlainToken.value) await copy(mcpPlainToken.value)
}

/** MCP 端点：走统一 URL helper，兼容 API 独立域名与子路径部署 */
const mcpEndpoint = computed(() => buildAbsoluteUrl('/mcp'))

/** 客户端配置示例：把端点与当前令牌拼成可直接粘贴的 JSON */
const mcpClientSnippet = computed(() => {
  const token = mcpPlainToken.value || t('manage.settings.mcpTokenPlaceholder')
  return JSON.stringify({
    mcpServers: {
      filecodebox: {
        url: mcpEndpoint.value,
        headers: { Authorization: `Bearer ${token}` }
      }
    }
  }, null, 2)
})

/** 过期保存时间：选项（天/小时/分钟/永久），永久=过期后不自动清理 */
const expiredRetentionOptions = computed(() => [
  { value: 'day', label: t('common.day') },
  { value: 'hour', label: t('common.hour') },
  { value: 'minute', label: t('common.minute') },
  { value: 'forever', label: t('send.expiration.units.forever') },
])
/** ExpirationSelector 双向绑定：字符串 ↔ number */
const expiredRetentionValueStr = computed({
  get: () => String(config.value.expiredRetentionValue || 1),
  set: (v: string) => { config.value.expiredRetentionValue = Math.max(1, parseInt(v) || 1) }
})

/** 当前限速匹配的档位（low/sd/hd/uhd/origin；不限速 → null） */
const matchedQualityTier = computed<string | null>(() => {
  const limitKb = Number(config.value.directRelaySpeedLimit) || 0
  if (limitKb <= 0) return null
  const bps = limitKb * 1024
  const table: Array<[string, number]> = [
    ['origin', 8000 * 1024],
    ['uhd', 4000 * 1024],
    ['hd', 1200 * 1024],
    ['sd', 500 * 1024],
    ['low', 250 * 1024],
  ]
  for (const [tier, need] of table) {
    if (bps >= need * 1.2) return tier
  }
  return 'low'
})

/** 默认视频流质量下拉：各档位元信息（分辨率 + 码率换算，供选项完整展示） */
const qualityTierMeta = computed(() => [
  { value: 'low', label: t('manage.settings.qualityLow'), resolution: '640×360', kb: 250 },
  { value: 'sd', label: t('manage.settings.qualitySd'), resolution: '640×480', kb: 500 },
  { value: 'hd', label: t('manage.settings.qualityHd'), resolution: '1280×720', kb: 1200 },
  { value: 'uhd', label: t('manage.settings.qualityUhd'), resolution: '2560×1440', kb: 4000 },
  { value: 'origin', label: t('manage.settings.qualityOrigin'), resolution: '不压缩', kb: 8000 },
  { value: 'auto', label: t('manage.settings.qualityAuto'), resolution: '按带宽自动匹配', kb: 0 },
])
const pickQuality = (value: string) => {
  config.value.mediaDefaultQuality = value
}

// ==================== TURN 中继服务器：表单式编辑 ====================
interface TurnRow {
  urls: string
  username: string
  credential: string
}
const turnRows = ref<TurnRow[]>([])

/** 从配置数组初始化表单行 */
const initTurnRows = () => {
  const list = config.value.directTurnServers
  turnRows.value = Array.isArray(list) && list.length
    ? list.map((r) => ({ urls: r?.urls || '', username: r?.username || '', credential: r?.credential || '' }))
    : []
}
/** 表单行 → 配置数组（过滤空地址行） */
const syncTurnRows = () => {
  config.value.directTurnServers = turnRows.value
    .filter((r) => r.urls.trim())
    .map((r) => ({ urls: r.urls.trim(), username: r.username.trim(), credential: r.credential.trim() }))
}
const addTurnRow = () => {
  turnRows.value = [...turnRows.value, { urls: '', username: '', credential: '' }]
}
const removeTurnRow = (idx: number) => {
  turnRows.value = turnRows.value.filter((_, i) => i !== idx)
  syncTurnRows()
}
// 配置外部刷新（如保存回显）时重建表单行
watch(() => config.value.directTurnServers, () => initTurnRows())

onMounted(() => {
  initTurnRows()
  void refreshConfig()
})

/** 主题选择：本地立即应用（含持久化）并保存为站点默认 */
const onThemeChange = async (event: Event) => {
  const id = (event.target as HTMLSelectElement).value as ThemeId
  setTheme(id)
  await updateConfig({ spaTheme: id })
}
</script>

<template>
  <div class="p-6 h-full overflow-y-auto custom-scrollbar">
    <!-- 加载中遮罩 -->
    <div v-if="isLoading" class="fixed inset-0 bg-black/20 flex items-center justify-center z-50"
      role="status" aria-label="loading">
      <div class="px-6 py-4 rounded-lg shadow-lg text-sm font-medium"
        :class="[isDarkMode ? 'bg-gray-800 text-white' : 'bg-white text-gray-700']">
        {{ t('common.loading') }}
      </div>
    </div>

    <!-- Tab 切换：与统一管理页同款样式，六个配置分类互斥切换 -->
    <div class="mb-6 flex border-b flex-wrap" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
      <button
        v-for="group in settingTabs"
        :key="group.key"
        type="button"
        @click="activeGroup = group.key"
        class="px-4 py-3 text-sm font-medium transition-colors duration-200 border-b-2 -mb-px whitespace-nowrap"
        :class="[
          activeGroup === group.key ? 'border-indigo-500' : 'border-transparent hover:text-gray-600',
          isDarkMode
            ? activeGroup === group.key
              ? 'text-indigo-400'
              : 'text-gray-400 hover:text-gray-200'
            : activeGroup === group.key
              ? 'text-indigo-600'
              : 'text-gray-500 hover:text-gray-700'
        ]"
      >
        <component :is="group.icon" class="w-4 h-4 inline mr-2" />
        {{ t(group.labelKey) }}
      </button>
    </div>

    <div>
      <!-- ========== 分组1：站点信息（全局生效） ========== -->
      <div v-if="activeGroup === 'siteInfo'">
        <div class="rounded-xl border p-5" :class="[isDarkMode ? 'border-gray-700 bg-gray-800/50' : 'border-gray-200 bg-gray-50/50']">
          <div class="mb-4 flex items-center gap-3">
            <div class="p-2 rounded-lg" :class="[isDarkMode ? 'bg-indigo-900/40 text-indigo-400' : 'bg-indigo-100 text-indigo-600']">
              <GlobeIcon class="w-5 h-5" />
            </div>
            <div>
              <h3 class="text-base font-medium" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ t('manage.settings.group.siteInfo') }}
                <span class="ml-2 text-[10px] px-2 py-1 rounded-full font-medium" :class="[isDarkMode ? 'bg-emerald-900/40 text-emerald-400' : 'bg-emerald-100 text-emerald-700']">{{ t('manage.settings.scope.global') }}</span>
              </h3>
              <p class="text-xs mt-0.5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.settings.group.siteInfoDesc') }}</p>
            </div>
          </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.siteName') }}
            </label>
            <input type="text" v-model="config.name"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
          </div>

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.websiteDescription') }}
            </label>
            <input type="text" v-model="config.description"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
          </div>

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.keywords') }}
            </label>
            <input type="text" v-model="config.keywords"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
          </div>

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.background') }}
            </label>
            <input type="text" v-model="config.background"
              :placeholder="t('admin.settings.backgroundPlaceholder')"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
            <HelpTooltip :text="t('admin.settings.backgroundHint')" :summary="t('hintBrief.background')" class="mt-1" />
          </div>

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.backgroundOpacity') }}
            </label>
            <input type="number" min="0" max="1" step="0.05" v-model.number="config.opacity"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
            <HelpTooltip :text="t('admin.settings.backgroundOpacityHint')" :summary="t('hintBrief.backgroundOpacity')" class="mt-1" />
          </div>

          <!-- 卡片如何适应背景图：全站生效，档位 0 保持实色，1 磨砂，2 半透明 -->
          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.glassEffect') }}
            </label>
            <select
              v-model.number="config.glassEffect"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border appearance-none bg-no-repeat bg-right focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none cursor-pointer"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400'
              ]" style="
                background-image: url('data:image/svg+xml;charset=US-ASCII,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2220%22%20height%3D%2220%22%20viewBox%3D%220%200%2020%2020%22%20fill%3D%22none%22%3E%3Cpath%20d%3D%22M7%208l3%203%203-3%22%20stroke%3D%22%236B7280%22%20stroke-width%3D%222%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E');
              ">
              <option :value="0">{{ t('admin.settings.glassEffectNone') }}</option>
              <option :value="1">{{ t('admin.settings.glassEffectFrosted') }}</option>
              <option :value="2">{{ t('admin.settings.glassEffectTransparent') }}</option>
            </select>
            <HelpTooltip :text="t('admin.settings.glassEffectHint')" :summary="t('hintBrief.glassEffect')" class="mt-1" />
          </div>

          <div v-if="config.glassEffect !== 0" class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <SettingNumberInput
              v-model="config.glassBlur"
              :label="t('admin.settings.glassBlur')"
              :min="1"
              :max="30"
              :suffix="t('admin.settings.glassBlurUnit')"
            />
            <SettingNumberInput
              v-model="config.glassOpacity"
              :label="t('admin.settings.glassOpacity')"
              suffix=""
              :min="0.7"
              :max="1"
              :step="0.01"
            />
          </div>
          <HelpTooltip
            v-if="config.glassEffect !== 0"
            :text="t('admin.settings.glassAdvancedHint')"
            :summary="t('hintBrief.glassAdvanced')"
            class="mb-2"
          />

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.shareDomain') }}
            </label>
            <input type="text" v-model="config.shareDomain"
              :placeholder="t('admin.settings.shareDomainPlaceholder')"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
            <HelpTooltip :text="t('admin.settings.shareDomainHint')" :summary="t('hintBrief.shareDomain')" class="mt-1" />
          </div>

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.wsBaseUrl') }}
            </label>
            <input type="text" v-model="config.wsBaseUrl"
              :placeholder="t('admin.settings.wsBaseUrlPlaceholder')"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
            <HelpTooltip :text="t('admin.settings.wsBaseUrlHint')" :summary="t('hintBrief.wsBaseUrl')" class="mt-1" />
          </div>

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('manage.settings.notificationTitle') }}
            </label>
            <input type="text" v-model="config.notify_title"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
              ]" />
          </div>
        </div>

        <div class="space-y-2">
          <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
            {{ t('manage.settings.notificationContent') }}
          </label>
          <textarea v-model="config.notify_content" rows="3"
            class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border resize-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
            :class="[
              isDarkMode
                ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
            ]"></textarea>
        </div>

        <div class="space-y-2">
          <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
            {{ t('manage.settings.pageExplain') }}
          </label>
          <textarea v-model="config.page_explain" rows="3"
            class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border resize-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
            :class="[
              isDarkMode
                ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
            ]"></textarea>
          <HelpTooltip :text="t('manage.settings.pageExplainHint')" :summary="t('hintBrief.pageExplain')" class="mt-1" />
        </div>

        <SettingSwitch
          :label="t('manage.settings.guestUpload')"
          :model-value="config.openUpload"
          :enabled-text="t('common.enabled')"
          :disabled-text="t('common.disabled')"
          @toggle="toggleConfigFlag('openUpload')"
        />

        <div class="space-y-2">
          <SettingSwitch
            :label="t('manage.settings.showAdminEntry')"
            :model-value="config.showAdminEntry"
            :enabled-text="t('common.enabled')"
            :disabled-text="t('common.disabled')"
            @toggle="toggleConfigFlag('showAdminEntry')"
          />
          <HelpTooltip :text="t('manage.settings.showAdminEntryHint')" :summary="t('hintBrief.showAdminEntry')" class="mt-1" />
        </div>
      </div>
      </div>

      <!-- ========== 分组2：界面与后台（全局 + 后台管理） ========== -->
      <div v-else-if="activeGroup === 'themeAdmin'">
        <div class="rounded-xl border p-5" :class="[isDarkMode ? 'border-gray-700 bg-gray-800/50' : 'border-gray-200 bg-gray-50/50']">
          <div class="mb-4 flex items-center gap-3">
            <div class="p-2 rounded-lg" :class="[isDarkMode ? 'bg-purple-900/40 text-purple-400' : 'bg-purple-100 text-purple-600']">
              <PaletteIcon class="w-5 h-5" />
            </div>
            <div>
              <h3 class="text-base font-medium" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ t('manage.settings.group.themeAdmin') }}
                <span class="ml-2 text-[10px] px-2 py-1 rounded-full font-medium" :class="[isDarkMode ? 'bg-emerald-900/40 text-emerald-400' : 'bg-emerald-100 text-emerald-700']">{{ t('manage.settings.scope.global') }} + {{ t('manage.settings.scope.admin') }}</span>
              </h3>
              <p class="text-xs mt-0.5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.settings.group.themeAdminDesc') }}</p>
            </div>
          </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('manage.settings.themeSelection') }}
            </label>
            <select
              :value="themeId"
              @change="onThemeChange"
              class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border appearance-none bg-no-repeat bg-right focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none cursor-pointer"
              :class="[
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white hover:border-gray-500'
                  : 'bg-white border-gray-300 hover:border-gray-400'
              ]" style="
                background-image: url('data:image/svg+xml;charset=US-ASCII,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2220%22%20height%3D%2220%22%20viewBox%3D%220%200%2020%2020%22%20fill%3D%22none%22%3E%3Cpath%20d%3D%22M7%208l3%203%203-3%22%20stroke%3D%22%236B7280%22%20stroke-width%3D%222%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E');
              ">
              <option v-for="theme in injectedThemes" :key="theme.id" :value="theme.id">
                {{ theme.name }}
              </option>
            </select>
            <HelpTooltip :text="t('manage.settings.themeSelectionHint')" :summary="t('hintBrief.themeSelection')" class="mt-1" />
          </div>

          <div class="space-y-2">
            <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
              {{ t('admin.settings.adminPassword') }}
            </label>
            <div class="relative">
              <input type="password" minlength="6" v-model="config.admin_token" :placeholder="t('admin.settings.passwordPlaceholder')"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
              <div class="absolute inset-y-0 right-0 flex items-center pr-3 text-sm text-gray-400"
                :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">
                <span class="text-xs">{{ t('admin.settings.passwordNote') }}</span>
              </div>
            </div>
          </div>
        </div>

        <div class="space-y-2">
          <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
            {{ t('manage.settings.robotsFile') }}
          </label>
          <textarea v-model="config.robotsText" rows="3"
            class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border resize-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
            :class="[
              isDarkMode
                ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
            ]"></textarea>
        </div>
      </div>
      </div>

      <!-- ========== 分组3：存储服务（全局） ========== -->
      <div v-else-if="activeGroup === 'storage'">
        <div class="rounded-xl border p-5" :class="[isDarkMode ? 'border-gray-700 bg-gray-800/50' : 'border-gray-200 bg-gray-50/50']">
          <div class="mb-4 flex items-center gap-3">
            <div class="p-2 rounded-lg" :class="[isDarkMode ? 'bg-sky-900/40 text-sky-400' : 'bg-sky-100 text-sky-600']">
              <DatabaseIcon class="w-5 h-5" />
            </div>
            <div>
              <h3 class="text-base font-medium" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ t('manage.settings.group.storage') }}
                <span class="ml-2 text-[10px] px-2 py-1 rounded-full font-medium" :class="[isDarkMode ? 'bg-emerald-900/40 text-emerald-400' : 'bg-emerald-100 text-emerald-700']">{{ t('manage.settings.scope.global') }}</span>
              </h3>
              <p class="text-xs mt-0.5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.settings.group.storageDesc') }}</p>
            </div>
          </div>

        <div class="space-y-2">
          <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
            {{ t('manage.settings.storagePath') }}
          </label>
          <input type="text" :placeholder="t('manage.settings.storagePathPlaceholder')" v-model="config.storage_path"
            class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
            :class="[
              isDarkMode
                ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
            ]" />
        </div>

        <div class="space-y-2">
          <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
            {{ t('manage.settings.storageMethod') }}
          </label>
          <select v-model="config.file_storage"
            class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border appearance-none bg-no-repeat bg-right focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none cursor-pointer"
            :class="[
              isDarkMode
                ? 'bg-gray-700 border-gray-600 text-white hover:border-gray-500'
                : 'bg-white border-gray-300 hover:border-gray-400'
            ]" style="
              background-image: url('data:image/svg+xml;charset=US-ASCII,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2220%22%20height%3D%2220%22%20viewBox%3D%220%200%2020%2020%22%20fill%3D%22none%22%3E%3Cpath%20d%3D%22M7%208l3%203%203-3%22%20stroke%3D%22%236B7280%22%20stroke-width%3D%222%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E');
            ">
            <option value="local">{{ t('manage.settings.localStorage') }}</option>
            <option value="s3">{{ t('manage.settings.s3Storage') }}</option>
            <option value="webdav">{{ t('manage.settings.webdavStorage') }}</option>
            <option value="onedrive">{{ t('manage.settings.onedriveStorage') }}</option>
          </select>
        </div>

        <!-- WebDAV 配置 -->
        <div v-if="config.file_storage === 'webdav'" class="space-y-4">
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                Webdav URL
              </label>
              <input type="text" :placeholder="t('manage.settings.webdavUrlPlaceholder')" v-model="config.webdav_url"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                Webdav Username
              </label>
              <input type="text" :placeholder="t('manage.settings.webdavUsernamePlaceholder')" v-model="config.webdav_username"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                Webdav Password
              </label>
              <input type="password" :placeholder="t('manage.settings.webdavPasswordPlaceholder')" v-model="config.webdav_password"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
          </div>
        </div>

        <!-- OneDrive 配置 -->
        <div v-if="config.file_storage === 'onedrive'" class="space-y-4">
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.onedriveDomain') }}
              </label>
              <input type="text" v-model="config.onedrive_domain"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.onedriveClientId') }}
              </label>
              <input type="text" v-model="config.onedrive_client_id"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.onedriveUsername') }}
              </label>
              <input type="text" v-model="config.onedrive_username"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.onedrivePassword') }}
              </label>
              <input type="password" v-model="config.onedrive_password"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.onedriveRootPath') }}
              </label>
              <input type="text" v-model="config.onedrive_root_path"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
          </div>
          <SettingSwitch
            :label="t('manage.settings.enableProxy')"
            :model-value="config.onedrive_proxy"
            :enabled-text="t('common.enabled')"
            :disabled-text="t('common.disabled')"
            @toggle="toggleConfigFlag('onedrive_proxy')"
          />
        </div>

        <!-- S3 配置 -->
        <div v-if="config.file_storage === 's3'" class="space-y-4">
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.s3AccessKeyId') }}
              </label>
              <input type="text" v-model="config.s3_access_key_id"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>

            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.s3SecretAccessKey') }}
              </label>
              <input type="password" v-model="config.s3_secret_access_key"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>

            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.s3BucketName') }}
              </label>
              <input type="text" v-model="config.s3_bucket_name"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>

            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.s3EndpointUrl') }}
              </label>
              <input type="text" v-model="config.s3_endpoint_url"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>

            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.s3RegionName') }}
              </label>
              <input type="text" v-model="config.s3_region_name" :placeholder="t('manage.settings.autoPlaceholder')"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>

            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.s3SignatureVersion') }}
              </label>
              <select v-model="config.s3_signature_version"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border appearance-none bg-no-repeat bg-right focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none cursor-pointer"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400'
                ]" style="
                  background-image: url('data:image/svg+xml;charset=US-ASCII,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2220%22%20height%3D%2220%22%20viewBox%3D%220%200%2020%2020%22%20fill%3D%22none%22%3E%3Cpath%20d%3D%22M7%208l3%203%203-3%22%20stroke%3D%22%236B7280%22%20stroke-width%3D%222%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E');
                ">
                <option value="s3v2">{{ t('manage.settings.s3v2') }}</option>
                <option value="s3v4">{{ t('manage.settings.s3v4') }}</option>
              </select>
            </div>

            <div class="space-y-2">
              <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.s3Hostname') }}
              </label>
              <input type="text" v-model="config.s3_hostname"
                class="w-full rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                :class="[
                  isDarkMode
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                    : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                ]" />
            </div>
          </div>

          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <SettingSwitch
              :label="t('manage.settings.enableProxy')"
              :model-value="config.s3_proxy"
              :enabled-text="t('common.enabled')"
              :disabled-text="t('common.disabled')"
              @toggle="toggleConfigFlag('s3_proxy')"
            />
          </div>
        </div>
      </div>
      </div>

      <!-- ========== 分组4：上传与分享限制（发送端生效） ========== -->
      <div v-else-if="activeGroup === 'uploadShare'">
        <div class="rounded-xl border p-5" :class="[isDarkMode ? 'border-gray-700 bg-gray-800/50' : 'border-gray-200 bg-gray-50/50']">
          <div class="mb-4 flex items-center gap-3">
            <div class="p-2 rounded-lg" :class="[isDarkMode ? 'bg-amber-900/40 text-amber-400' : 'bg-amber-100 text-amber-600']">
              <UploadCloudIcon class="w-5 h-5" />
            </div>
            <div>
              <h3 class="text-base font-medium" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ t('manage.settings.group.uploadShare') }}
                <span class="ml-2 text-[10px] px-2 py-1 rounded-full font-medium" :class="[isDarkMode ? 'bg-emerald-900/40 text-emerald-400' : 'bg-emerald-100 text-emerald-700']">{{ t('manage.settings.scope.send') }}</span>
              </h3>
              <p class="text-xs mt-0.5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.settings.group.uploadShareDesc') }}</p>
            </div>
          </div>

        <div class="space-y-5">
          <!-- 子分组：上传限制（文件分享与收件箱投递共用） -->
          <div>
            <h4 class="text-sm font-semibold mb-3 flex items-center gap-2" :class="[isDarkMode ? 'text-sky-300' : 'text-sky-700']">
              <UploadCloudIcon class="w-4 h-4" />
              {{ t('manage.settings.group.uploadLimit') }}
            </h4>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div class="space-y-2">
                <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                  {{ t('manage.settings.fileSizeLimit') }}
                </label>
                <div class="flex items-center space-x-2">
                  <input type="number" v-model="fileSize"
                    class="w-24 rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                    :class="[
                      isDarkMode
                        ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
                        : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
                    ]" />
                  <select v-model="sizeUnit"
                    class="rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                    :class="[
                      isDarkMode
                        ? 'bg-gray-700 border-gray-600 text-white hover:border-gray-500'
                        : 'bg-white border-gray-300 hover:border-gray-400'
                    ]">
                    <option value="KB">{{ t('manage.settings.fileSizeUnits.kb') }}</option>
                    <option value="MB">{{ t('manage.settings.fileSizeUnits.mb') }}</option>
                    <option value="GB">{{ t('manage.settings.fileSizeUnits.gb') }}</option>
                  </select>
                </div>
              </div>

              <SettingNumberInput
                v-model="config.globalStorageQuotaMB"
                :label="t('manage.settings.globalStorageQuota')"
                :suffix="t('manage.settings.fileSizeUnits.mb')"
                :min="0"
              />

              <SettingNumberInput
                v-model="config.uploadMinute"
                :label="t('manage.settings.uploadPerMinute')"
                :suffix="t('common.minute')"
              />

              <SettingNumberInput
                v-model="config.uploadRateLimitCount"
                :label="t('manage.settings.uploadRateLimitCount')"
                :suffix="t('common.times')"
                :min="1"
              />

              <SettingNumberInput
                v-model="config.maxSendFiles"
                :label="t('manage.settings.maxSendFiles')"
                :suffix="t('common.files')"
              />

              <!-- 分片上传：开关 + 分片大小（发送页/投递页大文件走分片断点续传时生效） -->
              <div class="space-y-2">
                <SettingSwitch
                  :label="t('manage.settings.chunkUploadNote')"
                  :model-value="config.enableChunk"
                  :enabled-text="t('common.enabled')"
                  :disabled-text="t('common.disabled')"
                  @toggle="toggleConfigFlag('enableChunk')"
                />
                <HelpTooltip :text="t('manage.settings.chunkUploadHint')" :summary="t('hintBrief.chunkUpload')" class="mt-1" />
              </div>

              <div class="space-y-2">
                <SettingNumberInput
                  :model-value="config.uploadChunkSize"
                  :min="1"
                  :max="100"
                  :label="t('manage.settings.uploadChunkSize')"
                  :suffix="t('manage.settings.fileSizeUnits.mb')"
                  @update:model-value="(v) => (config.uploadChunkSize = Number(v))"
                />
                <HelpTooltip :text="t('manage.settings.uploadChunkSizeHint')" :summary="t('hintBrief.uploadChunkSize')" class="mt-1" />
              </div>

              <div class="space-y-2">
                <SettingNumberInput
                  :model-value="config.chunkExpireHours"
                  :min="1"
                  :max="720"
                  :label="t('manage.settings.chunkExpireHours')"
                  :suffix="t('common.hour')"
                  @update:model-value="(v) => (config.chunkExpireHours = Number(v))"
                />
                <HelpTooltip :text="t('manage.settings.chunkExpireHoursHint')" :summary="t('hintBrief.chunkExpireHours')" class="mt-1" />
              </div>
            </div>
          </div>

          <!-- 子分组：文件 -->
          <div>
            <h4 class="text-sm font-semibold mb-3 flex items-center gap-2" :class="[isDarkMode ? 'text-indigo-300' : 'text-indigo-700']">
              <FileIcon class="w-4 h-4" />
              {{ t('manage.settings.group.uploadShareFiles') }}
            </h4>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SettingNumberInput
                v-model="config.maxTextLength"
                :label="t('manage.settings.maxTextLength')"
                :min="1"
                :suffix="t('common.chars')"
                width="10rem"
              />
              <FormInput
                v-model="config.fileTypeWhitelist"
                :label="t('manage.settings.fileTypeWhitelist')"
                :placeholder="t('manage.settings.fileTypeWhitelistPlaceholder')"
              />
            </div>
            <div class="space-y-2 mt-4">
              <SettingSwitch
                :label="t('manage.settings.fileMagicCheck')"
                :model-value="config.fileMagicCheck"
                :enabled-text="t('common.enabled')"
                :disabled-text="t('common.disabled')"
                @toggle="toggleConfigFlag('fileMagicCheck')"
              />
              <HelpTooltip :text="t('manage.settings.fileMagicCheckHint')" :summary="t('hintBrief.fileMagicCheck')" class="mt-1" />
            </div>
          </div>

          <!-- 子分组：收件箱 -->
          <div>
            <h4 class="text-sm font-semibold mb-3 flex items-center gap-2" :class="[isDarkMode ? 'text-emerald-300' : 'text-emerald-700']">
              <InboxIcon class="w-4 h-4" />
              {{ t('manage.settings.group.uploadShareInbox') }}
            </h4>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SettingNumberInput
                v-model="config.maxCollectionFiles"
                :label="t('manage.settings.maxCollectionFiles')"
                :suffix="t('common.files')"
              />

              <SettingNumberInput
                v-model="config.collectionDefaultMaxFiles"
                :label="t('manage.settings.collectionDefaultMaxFiles')"
                :suffix="t('common.files')"
              />

              <SettingNumberInput
                v-model="config.collectionDefaultExpireDays"
                :label="t('manage.settings.collectionDefaultExpireDays')"
                :suffix="t('common.day')"
              />
            </div>
          </div>

          <!-- 子分组：接入与安全（后台会话 / 部署自检）；MCP 鉴权已独立到「MCP 接入」tab -->
          <div>
            <h4 class="text-sm font-semibold mb-3 flex items-center gap-2" :class="[isDarkMode ? 'text-rose-300' : 'text-rose-700']">
              <ShieldCheckIcon class="w-4 h-4" />
              {{ t('manage.settings.group.accessSecurity') }}
            </h4>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div class="space-y-2">
                <SettingNumberInput
                  v-model="config.adminSessionExpireDays"
                  :label="t('manage.settings.adminSessionExpireDays')"
                  :min="1"
                  :max="365"
                  :suffix="t('common.day')"
                />
                <HelpTooltip :text="t('manage.settings.adminSessionExpireDaysHint')" :summary="t('hintBrief.adminSessionExpireDays')" class="mt-1" />
              </div>

              <!-- 部署自检：服务端渲染的只读页面，新窗口打开（SPA 内路由到不了） -->
              <div class="space-y-2">
                <a
                  href="/setup"
                  target="_blank"
                  rel="noopener"
                  class="inline-flex items-center gap-1.5 text-sm font-medium text-indigo-500 hover:text-indigo-700"
                >
                  {{ t('manage.settings.deploymentCheck') }} ↗
                </a>
                <HelpTooltip :text="t('manage.settings.deploymentCheckHint')" :summary="t('hintBrief.deploymentCheck')" class="mt-1" />
              </div>
            </div>
          </div>

          <!-- 子分组：临时房间 -->
          <div>
            <h4 class="text-sm font-semibold mb-3 flex items-center gap-2" :class="[isDarkMode ? 'text-amber-300' : 'text-amber-700']">
              <HouseIcon class="w-4 h-4" />
              {{ t('manage.settings.group.directTransfer') }}
            </h4>
            <p class="text-xs mb-3" :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">
              {{ t('manage.settings.group.directTransferDesc') }}
            </p>

            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SettingSwitch
                :label="t('manage.settings.directRelayEnabled')"
                :model-value="config.directRelayEnabled"
                :enabled-text="t('common.enabled')"
                :disabled-text="t('common.disabled')"
                @toggle="toggleConfigFlag('directRelayEnabled')"
              />

              <SettingNumberInput
                v-model="config.directRelaySpeedLimit"
                :label="t('manage.settings.directRelaySpeedLimit')"
                :min="0"
                :suffix="t('manage.settings.kbPerSecond')"
              />

              <!-- 房间文件中转分片大小（KB，16~256） -->
              <div class="space-y-2">
                <SettingNumberInput
                  v-model="config.directRelayChunkSize"
                  :label="t('manage.settings.directRelayChunkSize')"
                  :min="16"
                  :max="256"
                  :suffix="t('manage.settings.kb')"
                />
                <HelpTooltip :text="t('manage.settings.directRelayChunkSizeHint')" :summary="t('hintBrief.directRelayChunkSize')" class="mt-1" />
              </div>

              <!-- 房间文件中转单文件大小上限（MB，0=不限制） -->
              <div class="space-y-2">
                <SettingNumberInput
                  v-model="config.directMaxRelaySize"
                  :label="t('manage.settings.directMaxRelaySize')"
                  :min="0"
                  :suffix="t('manage.settings.fileSizeUnits.mb')"
                />
                <HelpTooltip :text="t('manage.settings.directMaxRelaySizeHint')" :summary="t('hintBrief.directMaxRelaySize')" class="mt-1" />
              </div>

              <!-- 人员上限（含说明，同格） -->
              <div class="space-y-2">
                <SettingNumberInput
                  v-model="config.defaultMaxMembers"
                  :label="t('manage.settings.defaultMaxMembers')"
                  :min="0"
                  :suffix="t('common.people')"
                />
                <HelpTooltip :text="t('manage.settings.defaultMaxMembersHint')" :summary="t('hintBrief.defaultMaxMembers')" class="mt-1" />
              </div>

              <!-- 默认视频流质量档位（紧凑：与限速并排，选项仅档位名 + 限速匹配徽标） -->
              <div class="space-y-2">
                <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                  {{ t('manage.settings.mediaDefaultQuality') }}
                </label>
                <ThemeDropdown
                  :options="qualityTierMeta"
                  :model-value="config.mediaDefaultQuality"
                  width="w-40"
                  :placeholder="t('manage.settings.qualityAuto')"
                  @update:model-value="pickQuality($event as string)"
                >
                  <template #option="{ opt }">
                    <div class="flex items-center justify-between gap-2">
                      <span class="text-sm font-medium">{{ opt.label }}</span>
                      <span
                        v-if="matchedQualityTier === opt.value"
                        class="shrink-0 text-[10px] px-1.5 py-0.5 rounded-full font-medium"
                        :class="[isDarkMode ? 'bg-emerald-500/30 text-emerald-300' : 'bg-emerald-500/15 text-emerald-600']"
                      >
                        ✓ {{ t('manage.settings.relaySpeedMatchShort') }}
                      </span>
                    </div>
                  </template>
                </ThemeDropdown>
              </div>
            </div>

            <HelpTooltip :text="t('manage.settings.directRelayHint')" :summary="t('hintBrief.directRelay')" class="mt-1" />

            <div class="space-y-1">
              <label class="text-sm font-medium block" :class="[isDarkMode ? 'text-gray-200' : 'text-gray-700']">
                {{ t('manage.settings.directTurnServers') }}
              </label>
              <!-- TURN 中继服务器：表单式行编辑（地址/用户名/密码），替代 JSON 文本编辑 -->
              <div class="space-y-2">
                <div
                  v-for="(row, idx) in turnRows"
                  :key="idx"
                  class="rounded-lg border p-2 space-y-1.5"
                  :class="[isDarkMode ? 'border-gray-600 bg-gray-800/60' : 'border-gray-200 bg-gray-50/60']"
                >
                  <div class="flex items-center gap-2">
                    <span class="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-500 font-medium">{{ idx + 1 }}</span>
                    <input
                      v-model="row.urls"
                      @input="syncTurnRows"
                      placeholder="turn:host:3478?transport=udp"
                      spellcheck="false"
                      class="flex-1 min-w-0 rounded-md border px-2 py-1.5 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-indigo-500 transition-colors"
                      :class="[isDarkMode ? 'bg-gray-900 border-gray-600 text-gray-200 placeholder-gray-500' : 'bg-white border-gray-300 text-gray-900 placeholder-gray-400']"
                    />
                    <button
                      @click="removeTurnRow(idx)"
                      class="shrink-0 p-1.5 rounded-md transition-colors"
                      :class="[isDarkMode ? 'text-red-400 hover:bg-red-500/15' : 'text-red-500 hover:bg-red-50']"
                      :title="t('manage.settings.turnRemove')"
                    >
                      <Trash2Icon class="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <div class="grid grid-cols-2 gap-2">
                    <input
                      v-model="row.username"
                      @input="syncTurnRows"
                      :placeholder="t('manage.settings.turnUsername')"
                      spellcheck="false"
                      class="rounded-md border px-2 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500 transition-colors"
                      :class="[isDarkMode ? 'bg-gray-900 border-gray-600 text-gray-200 placeholder-gray-500' : 'bg-white border-gray-300 text-gray-900 placeholder-gray-400']"
                    />
                    <input
                      v-model="row.credential"
                      @input="syncTurnRows"
                      :placeholder="t('manage.settings.turnCredential')"
                      spellcheck="false"
                      class="rounded-md border px-2 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500 transition-colors"
                      :class="[isDarkMode ? 'bg-gray-900 border-gray-600 text-gray-200 placeholder-gray-500' : 'bg-white border-gray-300 text-gray-900 placeholder-gray-400']"
                    />
                  </div>
                </div>
                <p v-if="turnRows.length === 0" class="text-xs" :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">
                  {{ t('manage.settings.turnEmpty') }}
                </p>
                <button
                  @click="addTurnRow"
                  class="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md font-medium transition-colors"
                  :class="[
                    isDarkMode
                      ? 'bg-indigo-600 text-white hover:bg-indigo-500'
                      : 'bg-indigo-500 text-white hover:bg-indigo-600'
                  ]"
                >
                  <PlusIcon class="w-3.5 h-3.5" />
                  {{ t('manage.settings.turnAdd') }}
                </button>
              </div>
              <div class="flex items-start gap-2">
                <HelpTooltip :text="t('manage.settings.directTurnServersHint')" :summary="t('hintBrief.directTurnServers')" class="mt-1" />
                <code
                  class="shrink-0 text-[10px] font-mono px-1.5 py-0.5 rounded border"
                  :class="[
                    isDarkMode ? 'bg-gray-800 border-gray-700 text-gray-400' : 'bg-gray-50 border-gray-200 text-gray-500'
                  ]"
                  >[{"urls":"turn:host:3478?transport=udp","username":"user","credential":"pass"}]</code
                >
              </div>
            </div>
          </div>
          <!-- 子分组：共用 -->
          <div>
            <h4 class="text-sm font-semibold mb-3 flex items-center gap-2" :class="[isDarkMode ? 'text-amber-300' : 'text-amber-700']">
              <Settings2Icon class="w-4 h-4" />
              {{ t('manage.settings.group.uploadShareCommon') }}
            </h4>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <SettingNumberInput
                v-model="config.codeLength"
                :label="t('manage.settings.codeLength')"
                :min="4"
                :max="12"
                :suffix="t('common.digits')"
              />

              <div class="space-y-2">
                <label class="block text-sm font-medium mb-2" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                  {{ t('manage.settings.expirationType') }}
                </label>
                <div class="flex flex-wrap gap-3">
                  <label v-for="style in ['day', 'hour', 'minute', 'forever', 'count']" :key="style"
                    class="relative inline-flex items-center group cursor-pointer">
                    <input type="checkbox" :value="style" v-model="config.expireStyle" class="peer sr-only" />
                    <div class="px-4 py-2 rounded-full border-2 transition-all duration-200 select-none" :class="[
                      config.expireStyle.includes(style)
                        ? isDarkMode
                          ? 'bg-indigo-600 border-indigo-600 text-white'
                          : 'bg-indigo-600 border-indigo-600 text-white'
                        : isDarkMode
                          ? 'bg-gray-700 border-gray-600 text-gray-300 hover:border-indigo-500'
                          : 'bg-white border-gray-300 text-gray-700 hover:border-indigo-500'
                    ]">
                      {{ t(`manage.settings.expiration.${style}`) }}
                    </div>
                  </label>
                </div>
              </div>
            </div>

            <!-- 过期保存时间：记录/收件箱/房间过期后宽限保留，到期由后台自动清理（含文件） -->
            <div class="space-y-2 pt-1">
              <span class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                {{ t('manage.settings.expiredRetention') }}
              </span>
              <ExpirationSelector
                v-model:expiration-method="config.expiredRetentionStyle"
                v-model:expiration-value="expiredRetentionValueStr"
                :options="expiredRetentionOptions"
                :label="null"
              />
              <HelpTooltip :text="t('manage.settings.expiredRetentionHint')" :summary="t('hintBrief.expiredRetention')" class="mt-1" />
            </div>
          </div>
        </div>
      </div>
      </div>

      <!-- ========== 分组5：访问保护（取件/访问生效） ========== -->
      <div v-else-if="activeGroup === 'accessProtect'">
        <div class="rounded-xl border p-5" :class="[isDarkMode ? 'border-gray-700 bg-gray-800/50' : 'border-gray-200 bg-gray-50/50']">
          <div class="mb-4 flex items-center gap-3">
            <div class="p-2 rounded-lg" :class="[isDarkMode ? 'bg-red-900/40 text-red-400' : 'bg-red-100 text-red-500']">
              <ShieldIcon class="w-5 h-5" />
            </div>
            <div>
              <h3 class="text-base font-medium" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ t('manage.settings.group.accessProtect') }}
                <span class="ml-2 text-[10px] px-2 py-1 rounded-full font-medium" :class="[isDarkMode ? 'bg-emerald-900/40 text-emerald-400' : 'bg-emerald-100 text-emerald-700']">{{ t('manage.settings.scope.access') }}</span>
              </h3>
              <p class="text-xs mt-0.5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.settings.group.accessProtectDesc') }}</p>
            </div>
          </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SettingNumberInput
            v-model="config.errorMinute"
            :label="t('manage.settings.errorPerMinute')"
            :suffix="t('common.minute')"
          />

          <SettingNumberInput
            v-model="config.errorCount"
            :label="t('manage.settings.errorCountLimit')"
            :suffix="t('common.times')"
          />
        </div>
        </div>
      </div>

      <!-- ========== 分组6：MCP 接入（Agent/CLI 结构化入口） ========== -->
      <div v-else-if="activeGroup === 'mcp'">
        <div class="rounded-xl border p-5 space-y-6" :class="[isDarkMode ? 'border-gray-700 bg-gray-800/50' : 'border-gray-200 bg-gray-50/50']">
          <div class="flex items-center gap-3">
            <div class="p-2 rounded-lg" :class="[isDarkMode ? 'bg-violet-900/40 text-violet-400' : 'bg-violet-100 text-violet-600']">
              <BotIcon class="w-5 h-5" />
            </div>
            <div>
              <h3 class="text-base font-medium" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ t('manage.settings.group.mcp') }}
                <span class="ml-2 text-[10px] px-2 py-1 rounded-full font-medium" :class="[isDarkMode ? 'bg-violet-900/40 text-violet-400' : 'bg-violet-100 text-violet-700']">{{ t('manage.settings.scope.agent') }}</span>
              </h3>
              <p class="text-xs mt-0.5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.settings.group.mcpDesc') }}</p>
            </div>
          </div>

          <!-- 端点信息 -->
          <div class="rounded-lg p-3 text-xs" :class="[isDarkMode ? 'bg-gray-900/60 text-gray-300' : 'bg-white text-gray-600']">
            <div class="font-mono flex flex-wrap items-center gap-2">
              <span class="font-semibold">POST {{ mcpEndpoint }}</span>
              <HelpTooltip :text="t('manage.settings.mcpEndpointHint')" :summary="t('hintBrief.mcpEndpoint')" />
            </div>
          </div>

          <!-- 总开关 + 旧策略开关 -->
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div class="space-y-2">
              <SettingSwitch
                :label="t('manage.settings.mcpEnabled')"
                :model-value="config.mcpEnabled"
                :enabled-text="t('common.enabled')"
                :disabled-text="t('common.disabled')"
                @toggle="toggleConfigFlag('mcpEnabled')"
              />
              <HelpTooltip :text="t('manage.settings.mcpEnabledHint')" :summary="t('hintBrief.mcpEnabled')" class="mt-1" />
            </div>
            <div class="space-y-2">
              <SettingSwitch
                :label="t('manage.settings.mcpRequireToken')"
                :model-value="config.mcpRequireToken"
                :enabled-text="t('common.enabled')"
                :disabled-text="t('common.disabled')"
                @toggle="toggleConfigFlag('mcpRequireToken')"
              />
              <HelpTooltip :text="t('manage.settings.mcpRequireTokenHint')" :summary="t('hintBrief.mcpRequireToken')" class="mt-1" />
            </div>
          </div>

          <!-- 独立接入口令 -->
          <div class="rounded-lg border p-4" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
            <div class="flex items-center gap-2 mb-1">
              <ShieldCheckIcon class="w-4 h-4" :class="isDarkMode ? 'text-emerald-400' : 'text-emerald-600'" />
              <h4 class="text-sm font-semibold" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">{{ t('manage.settings.mcpTokenTitle') }}</h4>
              <HelpTooltip :text="t('manage.settings.mcpTokenHint')" :summary="t('hintBrief.mcpToken')" />
            </div>
            <p class="text-xs mb-3" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
              {{ mcpTokenConfigured ? t('manage.settings.mcpTokenConfigured') : t('manage.settings.mcpTokenNotConfigured') }}
            </p>
            <div class="flex flex-wrap gap-2">
              <button type="button" @click="generateMcpToken" :disabled="mcpTokenBusy"
                class="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-50">
                <RefreshCwIcon class="w-4 h-4" /> {{ t('manage.settings.mcpTokenGenerate') }}
              </button>
              <button v-if="mcpTokenConfigured" type="button" @click="revokeMcpToken" :disabled="mcpTokenBusy"
                class="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md bg-red-600 text-white hover:bg-red-700 disabled:opacity-50">
                <Trash2Icon class="w-4 h-4" /> {{ t('manage.settings.mcpTokenRevoke') }}
              </button>
            </div>
            <div v-if="mcpPlainToken" class="mt-3 rounded-lg p-3" :class="[isDarkMode ? 'bg-amber-900/30 border border-amber-700' : 'bg-amber-50 border border-amber-300']">
              <p class="text-xs font-medium mb-2" :class="[isDarkMode ? 'text-amber-300' : 'text-amber-800']">{{ t('manage.settings.mcpTokenOnce') }}</p>
              <div class="flex items-center gap-2">
                <code class="flex-1 text-xs font-mono break-all select-all" :class="[isDarkMode ? 'text-amber-200' : 'text-amber-900']">{{ mcpPlainToken }}</code>
                <button type="button" @click="copyMcpToken" class="p-1.5 rounded" :class="[isDarkMode ? 'hover:bg-amber-800/50' : 'hover:bg-amber-100']" :title="t('common.copy')">
                  <CopyIcon class="w-4 h-4" />
                </button>
              </div>
            </div>
          </div>

          <!-- 能力授权 -->
          <div>
            <h4 class="text-sm font-semibold mb-3" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">{{ t('manage.settings.mcpCapabilities') }}</h4>
            <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div class="space-y-1" v-for="item in [
                { key: 'mcpAllowShare', label: 'mcpAllowShare', hint: 'mcpAllowShareHint', brief: 'mcpAllowShare' },
                { key: 'mcpAllowCollection', label: 'mcpAllowCollection', hint: 'mcpAllowCollectionHint', brief: 'mcpAllowCollection' },
                { key: 'mcpAllowRoom', label: 'mcpAllowRoom', hint: 'mcpAllowRoomHint', brief: 'mcpAllowRoom' }
              ]" :key="item.key">
                <SettingSwitch
                  :label="t(`manage.settings.${item.label}`)"
                  :model-value="config[item.key]"
                  :enabled-text="t('common.enabled')"
                  :disabled-text="t('common.disabled')"
                  @toggle="toggleConfigFlag(item.key as any)"
                />
                <HelpTooltip :text="t(`manage.settings.${item.hint}`)" :summary="t(`hintBrief.${item.brief}`)" class="mt-1" />
              </div>
            </div>
          </div>

          <!-- 额外权限控制：IP 白名单 + 限流 -->
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div class="space-y-1">
              <FormInput
                v-model="config.mcpIpWhitelist"
                :label="t('manage.settings.mcpIpWhitelist')"
                :placeholder="t('manage.settings.mcpIpWhitelistPlaceholder')"
              />
              <HelpTooltip :text="t('manage.settings.mcpIpWhitelistHint')" :summary="t('hintBrief.mcpIpWhitelist')" class="mt-1" />
            </div>
            <div class="space-y-1">
              <SettingNumberInput
                v-model="config.mcpRateLimitPerMinute"
                :label="t('manage.settings.mcpRateLimitPerMinute')"
                :min="0"
                :suffix="t('manage.settings.mcpRateLimitSuffix')"
              />
              <HelpTooltip :text="t('manage.settings.mcpRateLimitHint')" :summary="t('hintBrief.mcpRateLimit')" class="mt-1" />
            </div>
          </div>

          <!-- 客户端配置示例 -->
          <div>
            <div class="flex items-center gap-2 mb-2">
              <h4 class="text-sm font-semibold" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">{{ t('manage.settings.mcpClientExample') }}</h4>
              <HelpTooltip :text="t('manage.settings.mcpClientExampleHint')" :summary="t('hintBrief.mcpClientExample')" />
            </div>
            <div class="relative rounded-lg p-3" :class="[isDarkMode ? 'bg-gray-900' : 'bg-gray-800']">
              <button type="button" @click="copy(mcpClientSnippet)"
                class="absolute top-2 right-2 p-1.5 rounded text-gray-300 hover:bg-gray-700" :title="t('common.copy')">
                <CopyIcon class="w-4 h-4" />
              </button>
              <pre class="text-xs font-mono text-gray-200 whitespace-pre-wrap break-all pr-8">{{ mcpClientSnippet }}</pre>
            </div>
          </div>
        </div>
      </div>

      <!-- 保存按钮：所有分组共用一份，切到任意 tab 都能提交当前配置 -->
      <div class="mt-6 border-t pt-4 flex justify-end" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
        <button @click="submitConfig" :disabled="isLoading"
          class="px-6 py-2.5 bg-indigo-600 text-white rounded-md hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-indigo-500 transition-colors duration-200 disabled:opacity-50 disabled:cursor-not-allowed">
          {{ t('manage.settings.saveChanges') }}
        </button>
      </div>
    </div>
  </div>
</template>
<style scoped></style>
