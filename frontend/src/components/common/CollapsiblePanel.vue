<!--
  可折叠的「抽屉式」面板：标题栏常驻，内容点开才出现。

  ## 为什么需要它
  设置页与仪表盘都是「多个互不相干的分类纵向堆叠」，页面越长，管理员找一个
  开关的成本越高（要滚过全部内容）。抽屉式折叠能同时满足两件事：分类一眼可见，
  内容按需展开。

  ## 与普通手风琴的区别（刻意设计）
  - **不是单选**：点开第二个不会自动收起第一个。管理员经常要对照两处配置
    （比如「上传限制」与「访问保护」），强制单选会逼他反复来回点。
  - **`v-show` 而不是重建 DOM**：折叠只是 display:none，表单控件不丢状态、
    不触发重新挂载；代价是折叠时元素仍在 DOM 里（对这几百个节点的量级无所谓）。
  - **头部可换**：设置页用 props 渲染（图标+标题+作用域徽章），仪表盘用
    `#header` 插槽塞自己的 GroupHeader，两种形态共用同一套折叠行为。

  ## 状态由父组件持有
  `v-model:open` 受控，父组件才能实现「全部展开 / 全部收起」以及写 localStorage。
  组件内部不存状态，避免两处真相。
-->
<template>
  <section
    class="rounded-xl border transition-colors"
    :class="[isDarkMode ? 'border-gray-700 bg-gray-800/50' : 'border-gray-200 bg-gray-50/50']"
  >
    <!-- 默认头部：设置页用（props 驱动） -->
    <button
      v-if="!$slots.header"
      type="button"
      class="w-full flex items-start justify-between gap-3 p-5 text-left rounded-xl transition-colors"
      :class="[isDarkMode ? 'hover:bg-gray-800' : 'hover:bg-gray-100/70']"
      :aria-expanded="open"
      @click="toggle"
    >
      <div class="flex items-start gap-3 min-w-0">
        <div v-if="icon" class="p-2 rounded-lg shrink-0" :class="iconClass">
          <component :is="icon" class="w-5 h-5" />
        </div>
        <div class="min-w-0">
          <h3 class="text-base font-medium" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
            {{ title }}
          </h3>
          <p v-if="desc" class="text-xs mt-0.5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
            {{ desc }}
          </p>
        </div>
      </div>
      <div class="shrink-0 flex items-center gap-2">
        <span
          v-if="badge"
          class="text-[10px] px-2 py-1 rounded-full font-medium"
          :class="[isDarkMode ? 'bg-emerald-900/40 text-emerald-400' : 'bg-emerald-100 text-emerald-700']"
        >{{ badge }}</span>
        <ChevronDownIcon
          class="w-4 h-4 transition-transform duration-200"
          :class="[open ? 'rotate-180' : '', isDarkMode ? 'text-gray-400' : 'text-gray-500']"
        />
      </div>
    </button>

    <!-- 自定义头部：仪表盘用（塞 GroupHeader） -->
    <div
      v-else
      class="flex items-center justify-between gap-3 p-5 cursor-pointer rounded-xl"
      :class="[isDarkMode ? 'hover:bg-gray-800' : 'hover:bg-gray-100/70']"
      :aria-expanded="open"
      @click="toggle"
    >
      <div class="min-w-0 flex-1">
        <slot name="header" />
      </div>
      <ChevronDownIcon
        class="w-4 h-4 shrink-0 transition-transform duration-200"
        :class="[open ? 'rotate-180' : '', isDarkMode ? 'text-gray-400' : 'text-gray-500']"
      />
    </div>

    <div v-show="open" data-test="panel-body" :class="$slots.header ? 'px-5 pb-5' : 'px-5 pb-5'">
      <slot />
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, inject, type Component } from 'vue'
import { ChevronDownIcon } from 'lucide-vue-next'

const props = withDefaults(
  defineProps<{
    /** 折叠状态（受控；父组件用 v-model:open 管理，便于「全部展开」与持久化） */
    open: boolean
    title?: string
    desc?: string
    /** lucide 图标为函数组件，运行时类型需同时接受 Object 与 Function */
    icon?: Component
    /** 头部图标底色，与设置页原有的五个分组配色一致 */
    tone?: 'indigo' | 'purple' | 'sky' | 'amber' | 'red' | 'emerald'
    /** 作用域徽章文案（全局 / 发送端 / 取件端 …） */
    badge?: string
  }>(),
  { open: true, tone: 'indigo' }
)

const emit = defineEmits<{ (e: 'update:open', value: boolean): void }>()

const isDarkMode = inject('isDarkMode') as { value: boolean }

const toggle = () => emit('update:open', !props.open)

const iconClass = computed(() => {
  const map: Record<string, string> = {
    indigo: isDarkMode.value ? 'bg-indigo-900/40 text-indigo-400' : 'bg-indigo-100 text-indigo-600',
    purple: isDarkMode.value ? 'bg-purple-900/40 text-purple-400' : 'bg-purple-100 text-purple-600',
    sky: isDarkMode.value ? 'bg-sky-900/40 text-sky-400' : 'bg-sky-100 text-sky-600',
    amber: isDarkMode.value ? 'bg-amber-900/40 text-amber-400' : 'bg-amber-100 text-amber-600',
    red: isDarkMode.value ? 'bg-red-900/40 text-red-400' : 'bg-red-100 text-red-500',
    emerald: isDarkMode.value ? 'bg-emerald-900/40 text-emerald-400' : 'bg-emerald-100 text-emerald-600',
  }
  return map[props.tone] ?? map.indigo
})
</script>
