<template>
  <div class="space-y-2">
    <label class="block text-sm font-medium" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
      {{ label }}
    </label>
    <div class="flex flex-wrap items-center gap-2">
      <input
        type="number"
        :value="modelValue"
        :min="min"
        :max="max"
        :step="step"
        class="shrink-0 rounded-md shadow-sm px-4 py-2.5 transition-all duration-200 ease-in-out border focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
        :class="[
          isDarkMode
            ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400 hover:border-gray-500'
            : 'bg-white border-gray-300 hover:border-gray-400 placeholder-gray-500'
        ]"
        :style="{ width }"
        @input="handleInput"
      />
      <span :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">{{ suffix }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 系统设置里的数字输入框：值 + 单位后缀，自动钳到 min/max。
 *
 * ## 为什么钳是在 handleInput 里而不是只靠原生属性
 * min/max 只对步进器与表单校验生效，用户手输或粘贴超范围值时浏览器仍然接受。
 * 这里读 input.min/max 再回夹一次，保证 emit 出去的值一定落在区间内。
 *
 * ## 边界条件
 * - 清空输入框会 emit 0 而不是 NaN：配置项的 0 通常表示"关闭/不限"，
 *   而 NaN 一旦写进 payload 会让后端收到 null，语义完全不同。
 * - valueAsNumber 在某些输入法组合过程中会给出 NaN，此时直接 return，
 *   不 emit——否则用户还没输完就被强行改写成 0。
 *
 * ## 宽度为什么做成参数，而且用内联样式而不是类
 * 天数、份数、次数这类小数值 6rem 足够；但"文本分享/备注最大字符数"默认 200000、
 * 可调到 7 位以上，就得给更宽的值，否则用户没法确认自己填的是 20000 还是 200000。
 *
 * 两个实测结论决定了实现方式（别改回 Tailwind 类）：
 * 1. 这个 input 是 flex 子项，`min-width: auto` 会按输入框的内在最小尺寸（默认 size
 *    约 20 字符）撑住宽度 —— 类上的 `w-24` 直接被无视，实测计算宽度仍是 160px。
 *    只有内联 width 或显式 `min-width: 0` 才能真正收窄，所以宽度走 `:style`。
 * 2. 动态拼接类名依赖 Tailwind 的静态扫描，源码里没出现字面量就不会生成规则。
 *    内联样式没有这个问题。
 * 再配 `shrink-0`：窄屏下默认允许收缩，容器一挤数字又会被截掉。
 */
import { inject } from 'vue'

withDefaults(
  defineProps<{
    label: string
    modelValue: number
    suffix: string
    /** 可选数值范围（默认不限制） */
    min?: number
    max?: number
    /** 输入框宽度（CSS 长度）。默认 6rem；大位数配置项显式传更宽的值。 */
    width?: string
    /** 步进值。小数配置（如不透明度）需显式传，默认 1。 */
    step?: number
  }>(),
  { width: '6rem', step: 1 }
)

const isDarkMode = inject('isDarkMode')

const emit = defineEmits<{
  'update:modelValue': [value: number]
}>()

const handleInput = (event: Event) => {
  const input = event.target as HTMLInputElement
  if (!input.value) {
    emit('update:modelValue', 0)
    return
  }

  let nextValue = input.valueAsNumber
  if (Number.isNaN(nextValue)) return
  const props = input.min !== '' ? Number(input.min) : undefined
  const max = input.max !== '' ? Number(input.max) : undefined
  if (props !== undefined && nextValue < props) nextValue = props
  if (max !== undefined && nextValue > max) nextValue = max
  emit('update:modelValue', nextValue)
}
</script>
