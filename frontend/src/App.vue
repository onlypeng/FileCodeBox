<script setup lang="ts">
/**
 * 根组件外壳：主题类名、全局控件、路由转场、以及两个全局单例弹层的挂载点。
 *
 * ## 为什么业务逻辑都在 useAppShell 里
 * 本组件只做绑定，不持有状态。原因有二：一是 Reactivity 的 provide/inject 链
 * （isDarkMode / themeId / themes / isLoading ...）需要在一个稳定的地方建立，
 * 任何页面都能 inject；二是 UNAUTHORIZED 事件监听、路由 loading、后台配置同步
 * 这类副作用必须跟根组件生命周期绑定，移到这里才能保证刷新或跳转时不重复注册。
 *
 * ## 关键设计
 * - 主题靠根节点的 light/dark 类名驱动 CSS 变量，而不是给每个组件传 props，
 *   否则深层组件要逐层透传。
 * - 全局 Alert / Confirm 单例挂在这里而不是各页面各自渲染：
 *   多处同时渲染会导致弹层互相覆盖、z-index 打架。
 * - showGlobalControls 由路由 meta 决定（管理后台不需要公开页面的语言/主题切换，
 *   它自带主题入口），所以这里用 computed 读 meta，不写路由名白名单。
 *
 * ## 刻意不做
 * - 不做 <KeepAlive>：直连房间、发送/记录列表都持有实时连接或计时器，
 *   缓存实例会让已断开的连接"看起来还在"。
 */
import { computed } from 'vue'
import { RouterView } from 'vue-router'
import { storeToRefs } from 'pinia'
import ThemeToggle from './components/common/ThemeToggle.vue'
import LanguageSwitcher from './components/common/LanguageSwitcher.vue'
import AlertComponent from '@/components/common/AlertComponent.vue'
import ConfirmDialog from '@/components/common/ConfirmDialog.vue'
import { useAppShell } from '@/composables'
import { useConfigStore } from '@/stores/configStore'

const { isDarkMode, isLoading, route, showGlobalControls } = useAppShell()
const { config } = storeToRefs(useConfigStore())

/**
 * 背景图层全局只挂一份，所有页面共享：后台配置的 background 不再只作用于首页。
 * 协议白名单沿用首页旧逻辑——后台配置虽只有管理员能改，仍按不可信字符串处理，
 * 挡掉 javascript:/data: 这类伪协议，避免顺着 CSS url() 进到页面上下文。
 */
const backgroundImage = computed(() => {
  const raw = String(config.value.background || '').trim()
  if (!raw || /^(javascript|data|vbscript|file):/i.test(raw)) return ''
  return raw
})

const backgroundOpacity = computed(() => {
  const v = Number(config.value.opacity)
  return Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0.9
})

// 磨砂玻璃：档位 1/2 才让卡片半透明，档位 0 保持原有实色卡片。
// 强度通过 CSS 变量下发，避免每个页面各写一套 backdrop-filter。
const glassEffect = computed(() => {
  const v = Number(config.value.glassEffect)
  return v === 0 || v === 1 || v === 2 ? v : 1
})
const glassVars = computed(() => {
  const blur = Number(config.value.glassBlur)
  const opacity = Number(config.value.glassOpacity)
  return {
    '--glass-blur': `${Number.isFinite(blur) ? Math.min(30, Math.max(1, blur)) : 12}px`,
    // 0.7 是可读性下限：再低时背景图的高光/暗部会直接吞掉卡片文字。
    '--glass-opacity': String(
      Number.isFinite(opacity) ? Math.min(1, Math.max(0.7, opacity)) : 0.82
    )
  }
})
</script>

<template>
  <div
    :class="[
      'app-container',
      isDarkMode ? 'dark' : 'light',
      { 'has-bg-image': !!backgroundImage, 'glass-on': glassEffect !== 0 && !!backgroundImage, 'glass-blur': glassEffect === 1 }
    ]"
    :style="glassVars"
  >
    <!-- 全局背景图：fixed 保证长页面滚动时背景不跟着滚；pointer-events-none 不挡任何交互 -->
    <div
      v-if="backgroundImage"
      class="app-background-image"
      :style="{ backgroundImage: `url(${backgroundImage})`, opacity: backgroundOpacity }"
      aria-hidden="true"
    ></div>
    <!-- 页面内容必须抬到背景层之上：背景层 z-0，内容层 z-10 -->
    <div class="app-content-layer">
      <!-- 语言 / 主题切换：位于页面顶部文档流内，随页面滚动（不再固定悬浮在视口角落） -->
      <div v-if="showGlobalControls" class="flex items-center justify-end space-x-3 px-6 pt-5">
        <LanguageSwitcher />
        <ThemeToggle />
      </div>
      <div v-if="isLoading" class="loading-overlay">
        <div class="loading-spinner"></div>
      </div>
      <!-- key 用 fullPath 而非组件名：同组件不同参数（如换一个分享码）必须重建实例，
           否则组件被复用、内部 state 会残留上一个房间/上一个分享码的数据。
           不使用 out-in 过渡：旧组件淡出期间页面会短暂空白，新组件再淡入，
           视觉上像「先空一下再出来」，直接渲染更跟手。 -->
      <RouterView v-slot="{ Component }">
        <component :is="Component" :key="route.fullPath" />
      </RouterView>

      <AlertComponent />
      <ConfirmDialog />
    </div>
  </div>
</template>

<style>
.app-container {
  min-height: 100vh;
  width: 100%;
  background: var(--app-bg);
  transition: background 0.5s ease;
}

/* 背景图层：全站唯一一份。fixed 让长页面滚动时背景保持不动；
   pointer-events: none 保证它不会挡住卡片上的任何点击。 */
.app-background-image {
  position: fixed;
  inset: 0;
  z-index: 0;
  background-size: cover;
  background-position: center;
  background-repeat: no-repeat;
  pointer-events: none;
}

/* 页面内容统一抬到背景层之上，避免被 z-0 的背景盖住 */
.app-content-layer {
  position: relative;
  z-index: 10;
  min-height: 100vh;
}

/* 可读性薄纱：背景图很花时，标题 / Tab / 说明等不在卡片里的文字仍要有足够对比度。
   薄纱位于内容层内部、所有组件之下（z-index:-1），不会挡住点击。 */
.app-container.has-bg-image .app-content-layer::before {
  content: '';
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background: rgb(255 255 255 / 0.3);
}
.app-container.dark.has-bg-image .app-content-layer::before {
  background: rgb(17 24 39 / 0.34);
}

/*
 * 磨砂玻璃：给主卡片加 .glass-surface 即可。
 * 只在「有背景图 + 玻璃档位非 0」时生效，档位 0 完全不覆盖原有实色样式。
 * !important 是必要的：各页面卡片用 Tailwind 的 bg-white / bg-opacity-xx 组合，
 * 不加强制优先级会被工具类的 background-color 覆盖掉。
 */
.app-container.glass-on .glass-surface {
  background-color: rgb(255 255 255 / var(--glass-opacity)) !important;
  border-color: rgb(255 255 255 / 0.55) !important;
}
.app-container.glass-on.glass-blur .glass-surface {
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(1.4);
  backdrop-filter: blur(var(--glass-blur)) saturate(1.4);
}
.app-container.dark.glass-on .glass-surface {
  background-color: rgb(17 24 39 / var(--glass-opacity)) !important;
  border-color: rgb(255 255 255 / 0.14) !important;
}

/* 后台外壳：根保持透明让侧栏外露出背景图；内容区用接近实色的底板承载表单和表格，
   否则标题、Tab、输入框会直接压在背景图上，出现「文字看不清 / 组件像空白」。 */
.app-container.glass-on .glass-admin-root {
  background-color: transparent !important;
}
.app-container.glass-on .glass-admin-main {
  background-color: rgb(249 250 251 / 0.86) !important;
}
.app-container.dark.glass-on .glass-admin-main {
  background-color: rgb(17 24 39 / 0.86) !important;
}

/* 管理登录页：根节点原本是 bg-gray-50/900 实色，会整块盖住全局背景层。
   有背景图时改为透明，让全站背景透出；卡片本身已有玻璃样式保证可读性。 */
.app-container.has-bg-image .login-page-root {
  background-color: transparent !important;
}

/* Tailwind preflight 会把 input/textarea/select 的背景清空。
   浅色态很多控件只写了边框、没写 bg-white，背景图一开就变成透明空白；
   这里给所有文本类表单控件兜底，checkbox / radio / file / range 等自定义控件不受影响。 */
.app-container.glass-on input:not([type='checkbox']):not([type='radio']):not([type='file']):not([type='range']):not([type='hidden']),
.app-container.glass-on textarea,
.app-container.glass-on select {
  background-color: rgb(255 255 255 / 0.95) !important;
}
.app-container.dark.glass-on input:not([type='checkbox']):not([type='radio']):not([type='file']):not([type='range']):not([type='hidden']),
.app-container.dark.glass-on textarea,
.app-container.dark.glass-on select {
  background-color: rgb(31 41 55 / 0.95) !important;
}

.loading-overlay {
  position: fixed;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 9999;
}

.loading-spinner {
  width: 50px;
  height: 50px;
  border: 3px solid #fff;
  border-top: 3px solid #3498db;
  border-radius: 50%;
  animation: spin 1s linear infinite;
}

@keyframes spin {
  0% {
    transform: rotate(0deg);
  }

  100% {
    transform: rotate(360deg);
  }
}
</style>
