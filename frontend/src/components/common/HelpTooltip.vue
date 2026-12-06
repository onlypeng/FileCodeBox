<template>
  <span
    class="help-tip relative inline-flex max-w-full flex-wrap items-center align-middle gap-x-1.5 gap-y-0.5"
    @mouseenter="show"
    @mouseleave="hide"
    @focusin="show"
    @focusout="hide"
  >
    <!-- 常驻精简说明：一行可读的概要，详情仍收在问号气泡里 -->
    <span
      v-if="summary"
      class="text-xs leading-snug"
      :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']"
    >{{ summary }}</span>
    <button
      type="button"
      class="inline-flex h-4 w-4 items-center justify-center rounded-full border transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
      :class="[
        isDarkMode
          ? 'border-gray-500 text-gray-400 hover:border-indigo-400 hover:text-indigo-300'
          : 'border-gray-300 text-gray-400 hover:border-indigo-500 hover:text-indigo-600'
      ]"
      :aria-label="resolvedAriaLabel"
      :aria-expanded="visible"
      @click.stop="toggle"
      @keydown.esc="hide"
    >
      <CircleHelp :size="12" :stroke-width="2" />
    </button>

    <Transition name="help-tip-pop">
      <span
        v-if="visible"
        role="tooltip"
        class="help-tip-pop absolute left-1/2 z-50 w-max max-w-[min(20rem,70vw)] -translate-x-1/2 rounded-lg px-3 py-2 text-left text-xs leading-relaxed shadow-lg pointer-events-none"
        :class="[
          placement === 'top' ? 'bottom-full mb-2' : 'top-full mt-2',
          isDarkMode ? 'bg-gray-900 text-gray-200 ring-1 ring-gray-700' : 'bg-white text-gray-700 ring-1 ring-gray-200'
        ]"
      >
        <slot>{{ text }}</slot>
        <span
          class="absolute left-1/2 h-2 w-2 -translate-x-1/2 rotate-45"
          :class="[
            placement === 'top' ? '-bottom-1' : '-top-1',
            isDarkMode ? 'bg-gray-900' : 'bg-white'
          ]"
        />
      </span>
    </Transition>
  </span>
</template>

<script setup lang="ts">
/**
 * 问号提示：页面常驻一行精简说明（summary），冗长的字段详情收进悬浮气泡。
 * 不传 summary 时退回旧行为，只显示问号，方便极紧凑的布局继续复用。
 *
 * ## 为什么悬浮 + 点击都支持
 * 桌面端 hover 最自然；触屏没有 hover，必须能点开。click.stop 是为了不让
 * 嵌在 label 里的问号把 checkbox / 表单控件一起触发。focusin/focusout 让
 * 键盘 Tab 到问号时也能看到说明（aria-expanded 同步给辅助技术）。
 *
 * ## 气泡为什么用 pointer-events-none
 * 说明是纯展示内容，不需要选中或交互；一旦鼠标移上去，若气泡自身接收事件，
 * mouseleave 会在这个窄缝里反复触发，出现闪烁。禁用指针事件后，移出按钮
 * 立即隐藏，行为稳定。
 *
 * ## 宽度限制
 * w-max + max-w 让短说明自然收窄、长说明换行；`min(20rem,70vw)` 兼顾窄屏，
 * 避免气泡超出视口。文案本身通过 props/slot 传入，三语 i18n 由调用方负责。
 */
import { computed, inject, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { CircleHelp } from 'lucide-vue-next'

const props = withDefaults(
  defineProps<{
    /** 详细提示文案（也可用默认 slot 传入，支持含链接等富文本） */
    text?: string
    /** 常驻的精简说明，显示在问号左侧；不传则只显示问号 */
    summary?: string
    /** 气泡方向，靠近页面底部时改用 top，避免被视口裁切 */
    placement?: 'top' | 'bottom'
    /** 无障碍标签；留空则取 i18n 的 common.help，跟随界面语言 */
    ariaLabel?: string
  }>(),
  { text: '', summary: '', placement: 'bottom', ariaLabel: '' }
)

const { t } = useI18n()
const resolvedAriaLabel = computed(() => props.ariaLabel || t('common.help'))
const isDarkMode = inject('isDarkMode')
const visible = ref(false)
let hideTimer: ReturnType<typeof setTimeout> | undefined

const show = () => {
  if (hideTimer) clearTimeout(hideTimer)
  visible.value = true
}
const hide = () => {
  // 轻微延迟：鼠标在按钮与气泡之间移动时不会瞬间消失（气泡虽不接收指针，
  // 但从按钮移出的那一刻仍可能只是路过）
  hideTimer = setTimeout(() => {
    visible.value = false
  }, 80)
}
const toggle = () => {
  visible.value ? hide() : show()
}
</script>

<style scoped>
.help-tip-pop {
  white-space: normal;
}
.help-tip-pop-enter-active,
.help-tip-pop-leave-active {
  transition: opacity 0.12s ease, transform 0.12s ease;
}
.help-tip-pop-enter-from,
.help-tip-pop-leave-to {
  opacity: 0;
  transform: translateX(-50%) translateY(-4px);
}
</style>
