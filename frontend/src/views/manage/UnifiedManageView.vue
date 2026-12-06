<template>
  <div class="h-full p-6 flex flex-col overflow-hidden custom-scrollbar">
    <!-- Tab 切换 -->
    <div class="mb-6 flex border-b shrink-0" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        @click="activeTab = tab.key"
        class="px-6 py-3 text-sm font-medium transition-colors duration-200 border-b-2 -mb-px"
        :class="[
          activeTab === tab.key
            ? 'border-indigo-500'
            : 'border-transparent hover:text-gray-600',
          isDarkMode
            ? activeTab === tab.key
              ? 'text-indigo-400'
              : 'text-gray-400 hover:text-gray-200'
            : activeTab === tab.key
              ? 'text-indigo-600'
              : 'text-gray-500 hover:text-gray-700'
        ]"
      >
        <component :is="tab.icon" class="w-4 h-4 inline mr-2" />
        {{ t(tabLabelKey[tab.key]) }}
      </button>
    </div>

    <!-- 搜索栏（共用） -->
    <div class="mb-4 flex gap-3 flex-wrap items-center shrink-0">
      <div class="relative flex-1 min-w-[12rem]">
        <input
          type="text"
          :value="currentKeyword"
          @input="currentKeyword = ($event.target as HTMLInputElement).value"
          @keyup.enter="reloadCurrentTab"
          :class="[
            isDarkMode ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-400' : 'bg-white border-gray-300 text-gray-900',
            'w-full pl-10 pr-10 py-2.5 rounded-lg border focus:ring-2 focus:ring-indigo-500'
          ]"
          :placeholder="activeTab === 'files' ? t('manage.fileManage.searchPlaceholder') : activeTab === 'collections' ? t('admin.unifiedManage.searchCollection') : t('admin.unifiedManage.searchRoom')"
        />
        <SearchIcon class="absolute left-3 top-3 w-5 h-5" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" />
        <button
          v-if="currentKeyword"
          @click="clearSearch"
          class="absolute right-3 top-2.5 p-0.5 rounded-full transition-colors"
          :class="[isDarkMode ? 'text-gray-400 hover:text-gray-200' : 'text-gray-500 hover:text-gray-700']"
          :title="t('admin.unifiedManage.clearSearch')"
        >
          <XIcon class="w-4 h-4" />
        </button>
      </div>
      <!-- 状态筛选（多选下拉，置于搜索按钮前；选择仅暂存，点击查询按钮后生效，active+expired=全部） -->
      <ThemeDropdown
        :options="statusFilterOptions"
        :model-value="statusFilterSel"
        multi
        width="w-28"
        :placeholder="t('admin.unifiedManage.filterStatus')"
        @update:model-value="statusFilterSel = $event as string[]"
      />
      <!-- 健康度筛选（单选；与状态筛选是「与」关系，可叠加）。
           三个列表共用位置但取值域不同：文件有存储异常，收件箱有投递/取件码过期，
           房间有次数耗尽，所以选项按当前 tab 切换 -->
      <ThemeDropdown
        v-if="activeTab !== 'audit'"
        data-test="health-filter"
        :options="
          activeTab === 'collections'
            ? collectionHealthFilterOptions
            : activeTab === 'rooms'
              ? roomHealthFilterOptions
              : healthFilterOptions
        "
        :model-value="currentHealthSel"
        width="w-32"
        :placeholder="t('admin.unifiedManage.filterHealth')"
        @update:model-value="onHealthFilterChangeByTab($event as string)"
      />
      <!-- 视图预设：选中即套用该组筛选（含关键字/状态/健康度/排序），三个 tab 各一份 -->
      <ThemeDropdown
        v-if="activeTab !== 'audit'"
        data-test="preset-filter"
        :options="presetOptions"
        :model-value="currentPresetSelectedId"
        width="w-36"
        :placeholder="t('admin.unifiedManage.viewPreset')"
        @update:model-value="applyPreset($event as string)"
      />
      <button
        v-if="activeTab !== 'audit'"
        data-test="save-preset"
        @click="openPresetForm"
        class="px-3 py-2.5 rounded-lg border transition-colors text-sm"
        :class="[isDarkMode ? 'border-gray-600 text-gray-300 hover:bg-gray-700' : 'border-gray-300 text-gray-700 hover:bg-gray-100']"
        :title="t('admin.unifiedManage.savePresetHint')"
      >
        {{ t('admin.unifiedManage.savePreset') }}
      </button>
      <button
        v-if="activeTab !== 'audit' && currentPresetSelectedId"
        @click="removePreset"
        class="px-2 py-2.5 rounded-lg text-sm text-red-500 hover:text-red-700"
        :title="t('admin.unifiedManage.deletePreset')"
      >
        <TrashIcon class="w-4 h-4" />
      </button>
      <button @click="reloadCurrentTab" class="px-4 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white">
        {{ t('common.search') }}
      </button>
    </div>

    <!-- 保存视图预设的内联表单（不用弹窗：只有名字一个字段，弹层反而是负担） -->
    <div
      v-if="activeTab !== 'audit' && presetFormOpen"
      class="mb-3 flex items-center gap-2 shrink-0"
    >
      <input
        v-model="presetNameDraft"
        :placeholder="t('admin.unifiedManage.presetNamePlaceholder')"
        maxlength="40"
        class="px-3 py-1.5 rounded-md border text-sm w-56 focus:ring-2 focus:ring-indigo-500 outline-none"
        :class="[isDarkMode ? 'bg-gray-700 border-gray-600 text-white' : 'bg-white border-gray-300 text-gray-900']"
        @keyup.enter="confirmSavePreset"
      />
      <button @click="confirmSavePreset" class="text-sm text-indigo-500 hover:text-indigo-700">{{ t('common.confirm') }}</button>
      <button @click="presetFormOpen = false" class="text-sm" :class="[mutedTextColor]">{{ t('common.cancel') }}</button>
    </div>

    <!-- 汇总统计条（全站口径来自 /admin/file/summary；"本页"才按当前页算） -->
    <div v-if="activeTab === 'files'" class="mb-3 flex items-center gap-4 flex-wrap text-sm shrink-0" :class="[mutedTextColor]">
      <span>{{ t('admin.unifiedManage.statsTotalFiles') }}：<b :class="[primaryTextClass]">{{ fileSummary.total }}</b></span>
      <span>{{ t('admin.unifiedManage.statusActive') }}：<b :class="[primaryTextClass]">{{ fileSummary.active_count }}</b></span>
      <span>{{ t('admin.unifiedManage.statusExpired') }}：<b :class="[primaryTextClass]">{{ fileSummary.expired_count }}</b></span>
      <button
        @click="applyHealthFilter('attention')"
        class="underline decoration-dotted underline-offset-2 hover:text-amber-500 transition-colors"
        :title="t('admin.unifiedManage.healthAttentionHint')"
      >{{ t('admin.unifiedManage.healthAttention') }}：<b :class="[primaryTextClass]">{{ fileSummary.health_attention_count }}</b></button>
      <span v-if="fileSummary.expiring_soon_count > 0" :class="[isDarkMode ? 'text-amber-400' : 'text-amber-600']">
        {{ t('admin.unifiedManage.healthExpiringSoon') }}：{{ fileSummary.expiring_soon_count }}
      </span>
      <span v-if="fileSummary.storage_issue_count > 0" :class="[isDarkMode ? 'text-red-400' : 'text-red-600']">
        {{ t('admin.unifiedManage.healthStorageIssue') }}：{{ fileSummary.storage_issue_count }}
      </span>
      <span class="opacity-70">{{ t('admin.unifiedManage.statsTotalSize') }}（{{ t('admin.unifiedManage.thisPage') }}）：<b :class="[primaryTextClass]">{{ formatFileSize(fileTotalSize) }}</b></span>
      <span class="opacity-70">{{ t('admin.unifiedManage.statsRetrievals') }}（{{ t('admin.unifiedManage.thisPage') }}）：<b :class="[primaryTextClass]">{{ fileTotalUsed }}</b></span>
    </div>
    <!-- 收件箱统计条：全站口径（/admin/collection/summary），"本页"才按当前页算 -->
    <div v-else-if="activeTab === 'collections'" class="mb-3 flex items-center gap-4 flex-wrap text-sm shrink-0" :class="[mutedTextColor]">
      <span>{{ t('admin.unifiedManage.statsTotalCollections') }}：<b :class="[primaryTextClass]">{{ collectionSummary.total }}</b></span>
      <span>{{ t('admin.unifiedManage.statusActive') }}：<b :class="[primaryTextClass]">{{ collectionSummary.active_count }}</b></span>
      <span>{{ t('admin.unifiedManage.statusExpired') }}：<b :class="[primaryTextClass]">{{ collectionSummary.expired_count }}</b></span>
      <button
        @click="onCollectionHealthChange('attention')"
        class="underline decoration-dotted underline-offset-2 hover:text-amber-500 transition-colors"
        :title="t('admin.unifiedManage.healthAttentionHint')"
      >{{ t('admin.unifiedManage.healthAttention') }}：<b :class="[primaryTextClass]">{{ collectionSummary.health_attention_count }}</b></button>
      <span v-if="collectionSummary.expiring_soon_count > 0" :class="[isDarkMode ? 'text-amber-400' : 'text-amber-600']">
        {{ t('admin.unifiedManage.healthExpiringSoon') }}：{{ collectionSummary.expiring_soon_count }}
      </span>
      <span v-if="collectionSummary.delivery_expired_count > 0" :class="[isDarkMode ? 'text-amber-400' : 'text-amber-600']">
        {{ t('admin.unifiedManage.healthDeliveryExpired') }}：{{ collectionSummary.delivery_expired_count }}
      </span>
      <span v-if="collectionSummary.retrieve_expired_count > 0" :class="[isDarkMode ? 'text-amber-400' : 'text-amber-600']">
        {{ t('admin.unifiedManage.healthRetrieveExpired') }}：{{ collectionSummary.retrieve_expired_count }}
      </span>
      <span class="opacity-70">{{ t('admin.unifiedManage.statsFiles') }}：<b :class="[primaryTextClass]">{{ collectionSummary.total_files }}</b></span>
    </div>
    <!-- 房间统计条：全站口径（/admin/room/summary）；在线人数只能按本页算 -->
    <div v-else-if="activeTab === 'rooms'" class="mb-3 flex items-center gap-4 flex-wrap text-sm shrink-0" :class="[mutedTextColor]">
      <span>{{ t('admin.unifiedManage.statsTotalRooms') }}：<b :class="[primaryTextClass]">{{ roomSummary.total }}</b></span>
      <span>{{ t('admin.unifiedManage.statusActive') }}：<b :class="[primaryTextClass]">{{ roomSummary.active_count }}</b></span>
      <span>{{ t('admin.unifiedManage.statusExpired') }}：<b :class="[primaryTextClass]">{{ roomSummary.expired_count }}</b></span>
      <button
        @click="onRoomHealthChange('attention')"
        class="underline decoration-dotted underline-offset-2 hover:text-amber-500 transition-colors"
        :title="t('admin.unifiedManage.healthAttentionHint')"
      >{{ t('admin.unifiedManage.healthAttention') }}：<b :class="[primaryTextClass]">{{ roomSummary.health_attention_count }}</b></button>
      <span v-if="roomSummary.expiring_soon_count > 0" :class="[isDarkMode ? 'text-amber-400' : 'text-amber-600']">
        {{ t('admin.unifiedManage.healthExpiringSoon') }}：{{ roomSummary.expiring_soon_count }}
      </span>
      <span v-if="roomSummary.exhausting_count > 0" :class="[isDarkMode ? 'text-amber-400' : 'text-amber-600']">
        {{ t('admin.unifiedManage.healthExhausting') }}：{{ roomSummary.exhausting_count }}
      </span>
      <span class="opacity-70">{{ t('admin.unifiedManage.statsTotalMessages') }}：<b :class="[primaryTextClass]">{{ roomSummary.total_messages }}</b></span>
      <span class="opacity-70">{{ t('admin.unifiedManage.statsCachedFiles') }}：<b :class="[primaryTextClass]">{{ roomSummary.total_cached }}</b></span>
      <span class="opacity-70">{{ t('admin.unifiedManage.statsOnline') }}（{{ t('admin.unifiedManage.thisPage') }}）：<b :class="[primaryTextClass]">{{ roomTotalOnline }}</b></span>
    </div>

    <!-- 文件列表 Tab -->
    <div v-if="activeTab === 'files'" class="flex-1 min-h-0 flex flex-col">
      <!-- 本地文件入口：浏览 data/local 下运维预置的文件，直接生成分享码 -->
      <div class="mb-2 flex justify-end shrink-0">
        <button
          @click="openLocalFiles"
          class="text-xs px-3 py-1.5 rounded-md border transition-colors flex items-center gap-1.5"
          :class="[isDarkMode ? 'border-gray-600 text-gray-300 hover:bg-gray-700' : 'border-gray-300 text-gray-600 hover:bg-gray-100']"
          :title="t('admin.unifiedManage.localFilesHint')"
        >
          <FolderIcon class="w-3.5 h-3.5" />
          {{ t('admin.unifiedManage.localFiles') }}
        </button>
      </div>
      <!-- 批量操作栏 -->
      <div v-if="selectedFileIds.size > 0" class="mb-3 flex items-center gap-3 rounded-lg border px-4 py-2.5 flex-wrap shrink-0"
        :class="[isDarkMode ? 'border-indigo-700 bg-indigo-900/20' : 'border-indigo-200 bg-indigo-50']">
        <span class="text-sm" :class="[isDarkMode ? 'text-indigo-300' : 'text-indigo-700']">
          {{ t('admin.unifiedManage.selectedCount', { count: selectedFileIds.size }) }}
        </span>
        <button @click="batchCopyFileLinks" class="text-sm font-medium text-indigo-500 hover:text-indigo-700">
          {{ t('admin.unifiedManage.batchCopyLinks') }}
        </button>
        <button @click="batchCopyFileCodes" class="text-sm font-medium text-indigo-500 hover:text-indigo-700">
          {{ t('admin.unifiedManage.batchCopyCodes') }}
        </button>
        <button @click="batchDeleteFiles" class="text-sm font-medium text-red-500 hover:text-red-700">
          {{ t('admin.unifiedManage.batchDelete') }}
        </button>
        <button @click="selectedFileIds.clear()" class="text-sm" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
          {{ t('common.cancel') }}
        </button>
      </div>

      <!-- 文件表格：名称 / 取件码 / 文件数 / 取件次数 / 状态 / 创建时间 / 过期时间 / 操作 -->
      <div class="overflow-auto rounded-lg border flex-1 min-h-0 custom-scrollbar" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
        <table class="min-w-full divide-y unified-table" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-200']" :style="{ '--sticky-head-bg': isDarkMode ? '#111827' : '#f9fafb' }">
          <thead class="sticky top-0 z-10" :class="[isDarkMode ? 'bg-gray-900' : 'bg-gray-50']">
            <tr>
              <th class="px-4 py-3 w-10">
                <input
                  type="checkbox"
                  :checked="allFilesSelected"
                  @change="toggleSelectAllFiles"
                  class="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                />
              </th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortFilesBy('prefix')">{{ t('manage.fileManage.headers.name') }}{{ sortArrow(fileSort, 'prefix') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.retrievalCode') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortFilesBy('file_count')">{{ t('admin.unifiedManage.filesCount') }}{{ sortArrow(fileSort, 'file_count') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortFilesBy('used_count')">{{ t('admin.unifiedManage.retrievalCount') }}{{ sortArrow(fileSort, 'used_count') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.status') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.health') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortFilesBy('created_at')">{{ t('admin.unifiedManage.createdAt') }}{{ sortArrow(fileSort, 'created_at') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortFilesBy('expired_at')">{{ t('manage.fileManage.headers.expireInfo') }}{{ sortArrow(fileSort, 'expired_at') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.fileManage.headers.actions') }}</th>
            </tr>
          </thead>
          <tbody class="divide-y whitespace-nowrap" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-100']">
            <tr v-if="visibleFileList.length === 0">
              <td colspan="10" class="px-4 py-6 text-center text-sm" :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">{{ t('common.noData') }}</td>
            </tr>
            <template v-for="file in visibleFileList" :key="file.id">
              <tr class="hover:bg-opacity-50 transition-colors" :class="[isDarkMode ? 'hover:bg-gray-700' : 'hover:bg-gray-50']">
                <td class="px-4 py-3">
                  <input
                    type="checkbox"
                    :checked="selectedFileIds.has(file.id)"
                    @change="toggleSelectFile(file.id)"
                    class="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                  />
                </td>
                <td class="px-4 py-3">
                  <div class="flex items-center gap-2 min-w-0">
                    <FileIcon class="w-4 h-4 text-indigo-500 flex-shrink-0" />
                    <span class="text-sm truncate max-w-[160px]" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                      {{ file.prefix || file.code }}
                      <span v-if="file.remark" class="text-xs opacity-60 block truncate">{{ file.remark }}</span>
                    </span>
                  </div>
                </td>
                <td class="px-4 py-3">
                  <span class="flex items-center gap-1.5 text-sm font-mono" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                    {{ file.code }}
                    <button @click="copyText(file.code)" class="text-gray-400 hover:text-indigo-500 transition-colors" :title="t('common.copy')">
                      <CopyIcon class="w-3.5 h-3.5" />
                    </button>
                    <button @click="copyFileLink(file)" class="text-gray-400 hover:text-indigo-500 transition-colors" :title="t('admin.unifiedManage.copyLink')">
                      <LinkIcon class="w-3.5 h-3.5" />
                    </button>
                  </span>
                </td>
                <td class="px-4 py-3 text-sm" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">{{ file.is_multi_file ? (file.file_count || 0) : 1 }}</td>
                <td class="px-4 py-3 text-sm" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">{{ file.used_count }}</td>
                <td class="px-4 py-3">
                  <span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium"
                    :class="isFileExpired(file)
                      ? (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                      : (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700')">
                    {{ isFileExpired(file) ? t('admin.unifiedManage.expired') : t('admin.unifiedManage.active') }}
                  </span>
                </td>
                <td class="px-4 py-3">
                  <!-- 健康度：颜色由 severity 决定，文案取 state，悬停显示全部原因 -->
                  <span
                    class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium whitespace-nowrap"
                    :class="healthBadgeClass(file)"
                    :title="healthReasonText(file)"
                  >{{ healthLabel(file) }}</span>
                </td>
                <td class="px-4 py-3 text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ file.displayCreatedAt || '-' }}</td>
                <td class="px-4 py-3">
                  <span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium" :class="[
                    file.expired_at
                      ? (isDarkMode ? 'bg-yellow-900/30 text-yellow-400' : 'bg-yellow-100 text-yellow-800')
                      : (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-800')
                  ]">{{ file.displayExpiredAt }}</span>
                </td>
                <td class="px-4 py-3">
                  <div class="flex items-center gap-2">
                    <button data-test="file-view" @click="showFileDetail(file)" class="text-xs text-sky-500 hover:text-sky-700" :title="t('admin.unifiedManage.view')">
                      <EyeIcon class="w-4 h-4" />
                    </button>
                    <QuickExtendMenu target="file" :item="file" @extended="reloadAll" />
                    <button @click="openManage('file', file)" class="text-xs text-indigo-500 hover:text-indigo-700" :title="t('admin.unifiedManage.manage')">
                      <Settings2Icon class="w-4 h-4" />
                    </button>
                    <button @click="deleteFile(file.id)" class="text-xs text-red-500 hover:text-red-700">
                      <TrashIcon class="w-4 h-4" />
                    </button>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>

      <div class="mt-auto flex justify-between items-center flex-wrap gap-2 pt-3 shrink-0">
        <div class="flex items-center gap-2">
          <span class="text-sm" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
            {{ t('components.pagination.showing') }} {{ (fileParams.page - 1) * fileParams.size + 1 }}-{{ Math.min(fileParams.page * fileParams.size, fileParams.total) }} {{ t('components.pagination.of') }} {{ fileParams.total }} {{ t('components.pagination.total') }}
          </span>
          <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.itemsPerPage') }}</span>
          <ThemeDropdown :options="pageSizeOptions" :model-value="String(fileParams.size)" size="sm" width="w-16" @update:model-value="onFilePageSize($event as string)" />
        </div>
        <div class="flex gap-2 items-center">
          <button @click="fileParams.page > 1 && (fileParams.page--, loadFiles())" :disabled="fileParams.page <= 1"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.previous') }}</button>
          <button @click="fileParams.page * fileParams.size < fileParams.total && (fileParams.page++, loadFiles())" :disabled="fileParams.page * fileParams.size >= fileParams.total"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.next') }}</button>
        </div>
      </div>
    </div>

    <!-- 收件箱列表 Tab -->
    <div v-if="activeTab === 'collections'" class="flex-1 min-h-0 flex flex-col">
      <!-- 批量操作栏 -->
      <div v-if="selectedCollectionIds.size > 0" class="mb-3 flex items-center gap-3 rounded-lg border px-4 py-2.5 flex-wrap shrink-0"
        :class="[isDarkMode ? 'border-indigo-700 bg-indigo-900/20' : 'border-indigo-200 bg-indigo-50']">
        <span class="text-sm" :class="[isDarkMode ? 'text-indigo-300' : 'text-indigo-700']">
          {{ t('admin.unifiedManage.selectedCount', { count: selectedCollectionIds.size }) }}
        </span>
        <button @click="batchCopyCollectionCodes" class="text-sm font-medium text-indigo-500 hover:text-indigo-700">
          {{ t('admin.unifiedManage.batchCopyCodes') }}
        </button>
        <button @click="batchDeleteCollections" class="text-sm font-medium text-red-500 hover:text-red-700">
          {{ t('admin.unifiedManage.batchDelete') }}
        </button>
        <button @click="selectedCollectionIds.clear()" class="text-sm" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
          {{ t('common.cancel') }}
        </button>
      </div>

      <!-- 收件箱表格：12 列挤在 880px 里会把「取件次数」压成一字一行，
           用 min-w + 表头 nowrap 顶开，横向滚动交给外层 overflow-auto -->
      <div class="overflow-auto rounded-lg border flex-1 min-h-0 custom-scrollbar" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
        <table class="w-full min-w-[1040px] divide-y unified-table" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-200']" :style="{ '--sticky-head-bg': isDarkMode ? '#111827' : '#f9fafb' }">
          <thead class="sticky top-0 z-10" :class="[isDarkMode ? 'bg-gray-900' : 'bg-gray-50']">
            <tr class="whitespace-nowrap">
              <th class="px-4 py-3 w-10">
                <input
                  type="checkbox"
                  :checked="allCollectionsSelected"
                  @change="toggleSelectAllCollections"
                  class="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                />
              </th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortCollectionsBy('title')">{{ t('admin.unifiedManage.name') }}{{ sortArrow(collectionSort, 'title') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.adminCode') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.retrieveCode') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.deliveryCode') }}</th>
              <!-- 文件数 / 取件次数并进名称单元格的第二行：12 列时这两列会把有效期限
                   和操作列挤出容器，而它们本身只是两个短数字，跟着对象名走更好扫 -->
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.status') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.health') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortCollectionsBy('created_at')">{{ t('admin.unifiedManage.createdAt') }}{{ sortArrow(collectionSort, 'created_at') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.expireInfo') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase sticky right-0 z-20 border-l" :class="[isDarkMode ? 'bg-gray-900 text-gray-400 border-gray-700' : 'bg-gray-50 text-gray-500 border-gray-200']">{{ t('manage.fileManage.headers.actions') }}</th>
            </tr>
          </thead>
          <tbody class="divide-y whitespace-nowrap" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-100']">
            <tr v-if="visibleCollectionList.length === 0">
              <td colspan="10" class="px-4 py-6 text-center text-sm" :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">{{ t('common.noData') }}</td>
            </tr>
            <tr v-for="col in visibleCollectionList" :key="col.id" class="hover:bg-opacity-50 transition-colors" :class="[isDarkMode ? 'hover:bg-gray-700' : 'hover:bg-gray-50']">
              <td class="px-4 py-3">
                <input
                  type="checkbox"
                  :checked="selectedCollectionIds.has(col.id)"
                  @change="toggleSelectCollection(col.id)"
                  class="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                />
              </td>
              <td class="px-4 py-3 text-sm" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                <div class="min-w-0">
                  <div class="flex items-center gap-2">
                    <InboxIcon class="w-4 h-4 text-indigo-500 flex-shrink-0" />
                    <span class="truncate max-w-[120px]">{{ col.title || '-' }}</span>
                  </div>
                  <p class="mt-0.5 text-xs" :class="[mutedTextColor]">
                    {{ t('admin.unifiedManage.fileCount') }} {{ col.file_count }}/{{ col.max_files }}
                    · {{ t('admin.unifiedManage.retrievalCount') }} {{ col.used_count ?? 0 }}
                  </p>
                </div>
              </td>
              <td class="px-4 py-3 text-sm font-mono" :class="[isDarkMode ? 'text-indigo-400' : 'text-indigo-600']">
                <span class="flex items-center gap-1.5">
                  {{ col.collection_code }}
                  <button @click="copyText(col.collection_code)" class="text-gray-400 hover:text-indigo-500 transition-colors" :title="t('common.copy')">
                    <CopyIcon class="w-3.5 h-3.5" />
                  </button>
                  <button @click="copyCollectionManageLink(col)" class="text-gray-400 hover:text-indigo-500 transition-colors" :title="t('admin.unifiedManage.copyLink')">
                    <LinkIcon class="w-3.5 h-3.5" />
                  </button>
                </span>
              </td>
              <td class="px-4 py-3 text-sm font-mono" :class="[isDarkMode ? 'text-emerald-400' : 'text-emerald-600']">
                <span class="flex items-center gap-1.5">
                  {{ col.retrieve_code || '-' }}
                  <template v-if="col.retrieve_code">
                    <button @click="copyText(col.retrieve_code)" class="text-gray-400 hover:text-emerald-500 transition-colors" :title="t('common.copy')">
                      <CopyIcon class="w-3.5 h-3.5" />
                    </button>
                    <button @click="copyCollectionRetrieveLink(col)" class="text-gray-400 hover:text-emerald-500 transition-colors" :title="t('admin.unifiedManage.copyLink')">
                      <LinkIcon class="w-3.5 h-3.5" />
                    </button>
                  </template>
                </span>
              </td>
              <td class="px-4 py-3 text-sm font-mono" :class="[isDarkMode ? 'text-amber-400' : 'text-amber-600']">
                <span class="flex items-center gap-1.5">
                  {{ col.delivery_code }}
                  <button @click="copyText(col.delivery_code)" class="text-gray-400 hover:text-amber-500 transition-colors" :title="t('common.copy')">
                    <CopyIcon class="w-3.5 h-3.5" />
                  </button>
                  <button @click="copyCollectionDeliveryLink(col)" class="text-gray-400 hover:text-amber-500 transition-colors" :title="t('admin.unifiedManage.copyLink')">
                    <LinkIcon class="w-3.5 h-3.5" />
                  </button>
                </span>
              </td>
              <td class="px-4 py-3">
                <span class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium" :class="[
                  col.is_expired
                    ? (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                    : (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700')
                ]">{{ col.is_expired ? t('admin.unifiedManage.expired') : t('admin.unifiedManage.active') }}</span>
              </td>
              <td class="px-4 py-3">
                <span
                  class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium whitespace-nowrap"
                  :class="healthBadgeClass(col)"
                  :title="healthReasonText(col)"
                >{{ healthLabel(col) }}</span>
              </td>
              <td class="px-4 py-3 text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ col.displayCreatedAt || '-' }}</td>
              <td class="px-4 py-3 text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
                <div>整箱：{{ formatExpireAt(col.expired_at, col.expire_style, (col.delivery_count ?? 0) - (col.delivery_used_count ?? 0)) }}</div>
                <div class="mt-0.5">投递：{{ formatExpireAt(col.delivery_expired_at, col.delivery_expire_style, (col.delivery_count ?? 0) - (col.delivery_used_count ?? 0)) }}</div>
                <div class="mt-0.5">取件：{{ formatExpireAt(col.retrieve_expired_at, col.retrieve_expire_style) }}</div>
              </td>
              <!-- 操作列 sticky：表格仍可能横向滚动（有效期限列本身很宽），
                   固定在右侧才能保证「不用滚到最右也能点」 -->
              <td class="px-4 py-3 sticky right-0 z-10 border-l" :class="[isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-100']">
                <div class="flex items-center gap-2">
                  <button data-test="collection-view" @click="showCollectionFiles(col)" class="text-xs text-sky-500 hover:text-sky-700" :title="t('admin.unifiedManage.view')">
                    <EyeIcon class="w-4 h-4" />
                  </button>
                  <QuickExtendMenu target="collection" :item="col" @extended="reloadAll" />
                  <button @click="openManage('collection', col)" class="text-xs text-indigo-500 hover:text-indigo-700" :title="t('admin.unifiedManage.manage')">
                    <Settings2Icon class="w-4 h-4" />
                  </button>
                  <button @click="deleteCollection(col.id)" class="text-xs text-red-500 hover:text-red-700">
                    <TrashIcon class="w-4 h-4" />
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="mt-auto flex justify-between items-center flex-wrap gap-2 pt-3 shrink-0">
        <div class="flex items-center gap-2">
          <span class="text-sm" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
            {{ t('components.pagination.showing') }} {{ (collectionParams.page - 1) * collectionParams.size + 1 }}-{{ Math.min(collectionParams.page * collectionParams.size, collectionParams.total) }} {{ t('components.pagination.of') }} {{ collectionParams.total }} {{ t('components.pagination.total') }}
          </span>
          <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.itemsPerPage') }}</span>
          <ThemeDropdown :options="pageSizeOptions" :model-value="String(collectionParams.size)" size="sm" width="w-16" @update:model-value="onCollectionPageSize($event as string)" />
        </div>
        <div class="flex gap-2 items-center">
          <button @click="collectionParams.page > 1 && (collectionParams.page--, loadCollections())" :disabled="collectionParams.page <= 1"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.previous') }}</button>
          <button @click="collectionParams.page * collectionParams.size < collectionParams.total && (collectionParams.page++, loadCollections())" :disabled="collectionParams.page * collectionParams.size >= collectionParams.total"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.next') }}</button>
        </div>
      </div>
    </div>

    <!-- 房间管理 Tab（聊天/传输/直连合并） -->
    <div v-if="activeTab === 'rooms'" class="flex-1 min-h-0 flex flex-col">
      <!-- 批量操作栏 -->
      <div v-if="selectedRoomIds.size > 0" class="mb-3 flex items-center gap-3 rounded-lg border px-4 py-2.5 flex-wrap shrink-0"
        :class="[isDarkMode ? 'border-indigo-700 bg-indigo-900/20' : 'border-indigo-200 bg-indigo-50']">
        <span class="text-sm" :class="[isDarkMode ? 'text-indigo-300' : 'text-indigo-700']">
          {{ t('admin.unifiedManage.selectedCount', { count: selectedRoomIds.size }) }}
        </span>
        <button @click="batchCopyRoomLinks" class="text-sm font-medium text-indigo-500 hover:text-indigo-700">
          {{ t('admin.unifiedManage.batchCopyLinks') }}
        </button>
        <button @click="batchDeleteRooms" class="text-sm font-medium text-red-500 hover:text-red-700">
          {{ t('admin.unifiedManage.batchDelete') }}
        </button>
        <button @click="selectedRoomIds.clear()" class="text-sm" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
          {{ t('common.cancel') }}
        </button>
      </div>

      <!-- 房间表格：名称 / 房间码 / 访问人员 / 功能 / 状态 / 创建时间 / 过期时间 / 操作 -->
      <div class="overflow-auto rounded-lg border flex-1 min-h-0 custom-scrollbar" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
        <table class="min-w-full divide-y unified-table" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-200']" :style="{ '--sticky-head-bg': isDarkMode ? '#111827' : '#f9fafb' }">
          <thead class="sticky top-0 z-10" :class="[isDarkMode ? 'bg-gray-900' : 'bg-gray-50']">
            <tr>
              <th class="px-4 py-3 w-10">
                <input
                  type="checkbox"
                  :checked="allRoomsSelected"
                  @change="toggleSelectAllRooms"
                  class="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                />
              </th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortRoomsBy('title')">{{ t('admin.unifiedManage.name') }}{{ sortArrow(roomSort, 'title') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.spaceCode') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortRoomsBy('online_count')">{{ t('admin.unifiedManage.accessCount') }}{{ sortArrow(roomSort, 'online_count') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.roomFeature') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.status') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.health') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase cursor-pointer select-none" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']" @click="sortRoomsBy('created_at')">{{ t('admin.unifiedManage.createdAt') }}{{ sortArrow(roomSort, 'created_at') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('admin.unifiedManage.expireInfo') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ t('manage.fileManage.headers.actions') }}</th>
            </tr>
          </thead>
          <tbody class="divide-y whitespace-nowrap" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-100']">
            <tr v-if="visibleRoomList.length === 0">
              <td colspan="10" class="px-4 py-6 text-center text-sm" :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">{{ t('common.noData') }}</td>
            </tr>
            <tr v-for="room in visibleRoomList" :key="room.id" class="hover:bg-opacity-50 transition-colors" :class="[isDarkMode ? 'hover:bg-gray-700' : 'hover:bg-gray-50']">
              <td class="px-4 py-3">
                <input
                  type="checkbox"
                  :checked="selectedRoomIds.has(room.id)"
                  @change="toggleSelectRoom(room.id)"
                  class="rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                />
              </td>
              <td class="px-4 py-3 text-sm" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                <div class="min-w-0">
                  <p class="truncate max-w-[160px]">{{ room.title || '-' }}</p>
                  <p class="text-xs" :class="[mutedTextColor]">
                    {{ t('admin.unifiedManage.maxMembers') }}: {{ room.max_members }}
                  </p>
                </div>
              </td>
              <td class="px-4 py-3">
                <span class="flex items-center gap-1.5 text-sm font-mono" :class="[isDarkMode ? 'text-indigo-400' : 'text-indigo-600']">
                  {{ room.room_code }}
                  <button @click="copyText(room.room_code)" class="text-gray-400 hover:text-indigo-500 transition-colors" :title="t('common.copy')">
                    <CopyIcon class="w-3.5 h-3.5" />
                  </button>
                  <button @click="copyRoomLink(room)" class="text-gray-400 hover:text-indigo-500 transition-colors" :title="t('admin.unifiedManage.copyLink')">
                    <LinkIcon class="w-3.5 h-3.5" />
                  </button>
                </span>
              </td>
              <td class="px-4 py-3">
                <span class="inline-flex items-center gap-1 text-sm" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']">
                  <span v-if="room.online_count > 0" class="w-2 h-2 rounded-full bg-green-500 inline-block"></span>
                  {{ room.online_count }}
                </span>
              </td>
              <!-- 功能：保存消息 / 文件缓存（后加房间功能信息） -->
              <td class="px-4 py-3">
                <div class="flex flex-col gap-1 min-w-[88px]">
                  <span
                    class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium w-fit"
                    :class="room.save_messages
                      ? (isDarkMode ? 'bg-indigo-900/40 text-indigo-300' : 'bg-indigo-50 text-indigo-600')
                      : (isDarkMode ? 'bg-gray-800 text-gray-500' : 'bg-gray-100 text-gray-400')"
                  >
                    {{ room.save_messages ? t('admin.unifiedManage.roomSaveMessages') : t('admin.unifiedManage.roomFeatureOff') }}
                  </span>
                  <span
                    class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium w-fit"
                    :class="room.cache_enabled
                      ? (isDarkMode ? 'bg-fuchsia-900/40 text-fuchsia-300' : 'bg-fuchsia-50 text-fuchsia-600')
                      : (isDarkMode ? 'bg-gray-800 text-gray-500' : 'bg-gray-100 text-gray-400')"
                  >
                    {{ room.cache_enabled ? t('admin.unifiedManage.roomCacheEnabled') : t('admin.unifiedManage.roomFeatureOff') }}
                  </span>
                </div>
              </td>
              <td class="px-4 py-3">
                <span class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium" :class="[
                  room.is_expired
                    ? (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                    : (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700')
                ]">{{ room.is_expired ? t('admin.unifiedManage.expired') : t('admin.unifiedManage.active') }}</span>
              </td>
              <td class="px-4 py-3">
                <span
                  class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium whitespace-nowrap"
                  :class="healthBadgeClass(room)"
                  :title="healthReasonText(room)"
                >{{ healthLabel(room) }}</span>
              </td>
              <td class="px-4 py-3 text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ room.displayCreatedAt }}</td>
              <td class="px-4 py-3 text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
                {{ formatExpireAt(room.expired_at, room.expire_style, room.expired_count) }}
              </td>
              <td class="px-4 py-3">
                <div class="flex items-center gap-2">
                  <button data-test="room-view" @click="showRoomDetail(room)" class="text-xs text-sky-500 hover:text-sky-700" :title="t('admin.unifiedManage.view')">
                    <EyeIcon class="w-4 h-4" />
                  </button>
                  <QuickExtendMenu target="room" :item="room" @extended="reloadAll" />
                  <button @click="openManage('room', room)" class="text-xs text-indigo-500 hover:text-indigo-700" :title="t('admin.unifiedManage.manage')">
                    <Settings2Icon class="w-4 h-4" />
                  </button>
                  <button @click="deleteRoom(room)" class="text-xs text-red-500 hover:text-red-700">
                    <TrashIcon class="w-4 h-4" />
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="mt-auto flex justify-between items-center flex-wrap gap-2 pt-3 shrink-0">
        <div class="flex items-center gap-2">
          <span class="text-sm" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
            {{ t('components.pagination.showing') }} {{ (roomParams.page - 1) * roomParams.size + 1 }}-{{ Math.min(roomParams.page * roomParams.size, roomParams.total) }} {{ t('components.pagination.of') }} {{ roomParams.total }} {{ t('components.pagination.total') }}
          </span>
          <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.itemsPerPage') }}</span>
          <ThemeDropdown :options="pageSizeOptions" :model-value="String(roomParams.size)" size="sm" width="w-16" @update:model-value="onRoomPageSize($event as string)" />
        </div>
        <div class="flex gap-2 items-center">
          <button @click="roomParams.page > 1 && (roomParams.page--, loadRooms())" :disabled="roomParams.page <= 1"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.previous') }}</button>
          <button @click="roomParams.page * roomParams.size < roomParams.total && (roomParams.page++, loadRooms())" :disabled="roomParams.page * roomParams.size >= roomParams.total"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.next') }}</button>
        </div>
      </div>
    </div>

    <!-- 审计日志 Tab -->
    <div v-if="activeTab === 'audit'" class="flex-1 min-h-0 flex flex-col">
      <!-- 结果过滤 -->
      <div class="mb-3 flex items-center gap-2 flex-wrap shrink-0">
        <span class="text-sm" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditResult') }}</span>
        <ThemeDropdown
          :options="auditResultOptions"
          :model-value="auditParams.result || 'all'"
          size="sm"
          width="w-28"
          @update:model-value="auditParams.result = $event === 'all' ? '' : String($event); auditParams.page = 1; loadAudit()"
        />
        <span class="ml-2 text-sm" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditAction') }}</span>
        <ThemeDropdown
          :options="auditActionOptions"
          :model-value="auditParams.action || 'all'"
          size="sm"
          width="w-36"
          @update:model-value="auditParams.action = $event === 'all' ? '' : String($event); auditParams.page = 1; loadAudit()"
        />
      </div>

      <div class="overflow-auto rounded-xl border flex-1 min-h-0 custom-scrollbar" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
        <table class="min-w-full divide-y unified-table" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-200']" :style="{ '--sticky-head-bg': isDarkMode ? '#111827' : '#f9fafb' }">
          <thead :class="[isDarkMode ? 'bg-gray-800' : 'bg-gray-50']">
            <tr>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditTime') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditAction') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditTarget') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditResult') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditDetail') }}</th>
              <th class="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider" :class="[mutedTextColor]">{{ t('admin.unifiedManage.auditIp') }}</th>
            </tr>
          </thead>
          <tbody class="divide-y" :class="[isDarkMode ? 'divide-gray-700 bg-gray-900' : 'divide-gray-200 bg-white']">
            <tr v-if="auditRows.length === 0">
              <td colspan="6" class="px-4 py-8 text-center text-sm" :class="[mutedTextColor]">
                {{ t('admin.unifiedManage.auditEmpty') }}
              </td>
            </tr>
            <tr v-for="row in auditRows" :key="row.id" class="transition-colors" :class="[isDarkMode ? 'hover:bg-gray-800' : 'hover:bg-gray-50']">
              <td class="px-4 py-3 text-xs whitespace-nowrap" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
                {{ row.created_at ? formatTimestamp(row.created_at) : '-' }}
              </td>
              <td class="px-4 py-3 text-sm" :class="[isDarkMode ? 'text-gray-200' : 'text-gray-800']">
                {{ auditActionLabel(row.action) }}
              </td>
              <td class="px-4 py-3">
                <span class="text-sm font-mono" :class="[isDarkMode ? 'text-indigo-400' : 'text-indigo-600']">{{ row.target_id || '-' }}</span>
              </td>
              <td class="px-4 py-3">
                <span class="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium" :class="[
                  row.result === 'success'
                    ? (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700')
                    : (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                ]">{{ row.result === 'success' ? t('admin.unifiedManage.auditResultSuccess') : (row.result === 'denied' ? t('admin.unifiedManage.auditResultDenied') : t('admin.unifiedManage.auditResultFailed')) }}</span>
              </td>
              <td class="px-4 py-3 text-sm max-w-[240px] truncate" :class="[isDarkMode ? 'text-gray-300' : 'text-gray-700']" :title="row.detail">
                {{ row.detail || '-' }}
              </td>
              <td class="px-4 py-3 text-xs font-mono" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ row.ip || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="mt-auto flex justify-between items-center flex-wrap gap-2 pt-3 shrink-0">
        <div class="flex items-center gap-2">
          <span class="text-sm" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
            {{ t('components.pagination.showing') }} {{ (auditParams.page - 1) * auditParams.size + 1 }}-{{ Math.min(auditParams.page * auditParams.size, auditParams.total) }} {{ t('components.pagination.of') }} {{ auditParams.total }} {{ t('components.pagination.total') }}
          </span>
          <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.itemsPerPage') }}</span>
          <ThemeDropdown :options="pageSizeOptions" :model-value="String(auditParams.size)" size="sm" width="w-16" @update:model-value="onAuditPageSize($event as string)" />
        </div>
        <div class="flex gap-2 items-center">
          <button @click="auditParams.page > 1 && (auditParams.page--, loadAudit())" :disabled="auditParams.page <= 1"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.previous') }}</button>
          <button @click="auditParams.page * auditParams.size < auditParams.total && (auditParams.page++, loadAudit())" :disabled="auditParams.page * auditParams.size >= auditParams.total"
            class="btn-secondary" :class="[isDarkMode ? 'bg-gray-700 text-gray-300 hover:bg-gray-600' : 'bg-gray-100 text-gray-700 hover:bg-gray-200']">{{ t('components.pagination.next') }}</button>
        </div>
      </div>
    </div>

    <!-- 收件箱文件弹窗 -->
    <div v-if="showFilesModal" class="fixed inset-0 z-50">
      <div class="fixed inset-0 bg-black/50 backdrop-blur-sm" @click="showFilesModal = false"></div>
      <div class="fixed inset-0 z-10 overflow-y-auto">
        <div class="flex min-h-full items-center justify-center p-4">
          <div class="relative w-full max-w-2xl rounded-2xl shadow-2xl p-6" :class="[isDarkMode ? 'bg-gray-800' : 'bg-white']">
            <div class="flex items-center justify-between mb-4">
              <h3 class="text-lg font-semibold flex items-center gap-2" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                <InboxIcon class="w-5 h-5 text-indigo-500" />
                {{ selectedCollection?.title || t('admin.unifiedManage.collectionFiles') }}
              </h3>
              <div class="flex items-center gap-2">
                <button @click="showFilesModal = false" class="p-1 rounded hover:bg-gray-200 dark:hover:bg-gray-700">
                  <svg class="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" /></svg>
                </button>
              </div>
            </div>
            <div class="space-y-2 max-h-72 overflow-y-auto">
              <div v-for="file in collectionFiles" :key="file.id"
                class="flex items-center justify-between p-3 rounded-lg" :class="[isDarkMode ? 'bg-gray-700/50' : 'bg-gray-50']">
                <div class="flex-1 min-w-0">
                  <p class="text-sm font-medium truncate" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">{{ file.file_name }}</p>
                  <p class="text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">
                    {{ formatFileSize(file.file_size) }}
                    <span v-if="file.uploader_name"> - {{ file.uploader_name }}</span>
                  </p>
                </div>
                <span class="text-xs px-2 py-0.5 rounded-full" :class="[
                  file.status === 'completed' ? (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700') :
                  file.status === 'uploading' ? (isDarkMode ? 'bg-yellow-900/30 text-yellow-400' : 'bg-yellow-100 text-yellow-700') :
                  (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                ]">{{ file.status }}</span>
              </div>
              <div v-if="collectionFiles.length === 0" class="text-center py-8" :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">
                {{ t('common.noData') }}
              </div>
            </div>
            <!-- 收件箱完整数据 + 生命周期 + 取件二维码 -->
            <div v-if="selectedCollection" class="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-4 mt-3 items-start border-t pt-3" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-100']">
              <div class="space-y-3 text-sm min-w-0">
                <!-- 结论行：状态 + 健康度（悬停看原因） -->
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium" :class="[
                    selectedCollection.is_expired
                      ? (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                      : (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700')
                  ]">{{ selectedCollection.is_expired ? t('admin.unifiedManage.expired') : t('admin.unifiedManage.active') }}</span>
                  <span
                    class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium"
                    :class="healthBadgeClass(selectedCollection)"
                    :title="healthReasonText(selectedCollection)"
                  >{{ healthLabel(selectedCollection) }}</span>
                  <span v-if="selectedCollection.description" class="text-xs truncate" :class="[mutedTextColor]">
                    {{ selectedCollection.description }}
                  </span>
                </div>

                <!-- 基本信息：三码 + 创建者 + 创建时间 -->
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-2">
                  <div class="flex items-center justify-between gap-3">
                    <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.adminCode') }}</span>
                    <span class="flex items-center gap-1.5 font-mono" :class="[primaryTextClass]">
                      {{ selectedCollection.collection_code }}
                      <button @click="copyText(selectedCollection.collection_code)" class="text-indigo-500 hover:text-indigo-700" :title="t('common.copy')"><CopyIcon class="w-3.5 h-3.5" /></button>
                      <button @click="copyCollectionManageLink(selectedCollection)" class="text-indigo-500 hover:text-indigo-700" :title="t('admin.unifiedManage.copyLink')"><LinkIcon class="w-3.5 h-3.5" /></button>
                    </span>
                  </div>
                  <div class="flex items-center justify-between gap-3">
                    <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.retrieveCode') }}</span>
                    <span class="flex items-center gap-1.5 font-mono" :class="[primaryTextClass]">
                      {{ selectedCollection.retrieve_code || '-' }}
                      <template v-if="selectedCollection.retrieve_code">
                        <button @click="copyText(selectedCollection.retrieve_code)" class="text-emerald-500 hover:text-emerald-700" :title="t('common.copy')"><CopyIcon class="w-3.5 h-3.5" /></button>
                        <button @click="copyCollectionRetrieveLink(selectedCollection)" class="text-emerald-500 hover:text-emerald-700" :title="t('admin.unifiedManage.copyLink')"><LinkIcon class="w-3.5 h-3.5" /></button>
                      </template>
                    </span>
                  </div>
                  <div class="flex items-center justify-between gap-3">
                    <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.deliveryCode') }}</span>
                    <span class="flex items-center gap-1.5 font-mono" :class="[primaryTextClass]">
                      {{ selectedCollection.delivery_code }}
                      <button @click="copyText(selectedCollection.delivery_code)" class="text-amber-500 hover:text-amber-700" :title="t('common.copy')"><CopyIcon class="w-3.5 h-3.5" /></button>
                      <button @click="copyCollectionDeliveryLink(selectedCollection)" class="text-amber-500 hover:text-amber-700" :title="t('admin.unifiedManage.copyLink')"><LinkIcon class="w-3.5 h-3.5" /></button>
                    </span>
                  </div>
                  <div class="flex items-center justify-between gap-3">
                    <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.detailCreator') }}</span>
                    <span class="truncate" :class="[primaryTextClass]">
                      {{ selectedCollection.creator_name || '-' }}
                      <span v-if="selectedCollection.creator_ip" class="text-xs font-mono" :class="[mutedTextColor]">{{ selectedCollection.creator_ip }}</span>
                    </span>
                  </div>
                  <div class="flex items-center justify-between gap-3">
                    <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.createdAt') }}</span>
                    <span :class="[primaryTextClass]">{{ selectedCollection.displayCreatedAt || '-' }}</span>
                  </div>
                  <div class="flex items-center justify-between gap-3">
                    <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.retrievalCount') }}</span>
                    <span :class="[primaryTextClass]">{{ selectedCollection.used_count ?? 0 }}</span>
                  </div>
                </div>

                <!-- 容量：文件数 + 投递次数（次数 -1 为不限） -->
                <div class="space-y-1.5">
                  <div class="flex items-center justify-between text-xs">
                    <span :class="[mutedTextColor]">{{ t('admin.unifiedManage.detailCapacity') }}</span>
                    <span :class="[primaryTextClass]">{{ selectedCollection.file_count }} / {{ selectedCollection.max_files }}</span>
                  </div>
                  <div class="h-1.5 rounded-full overflow-hidden" :class="[isDarkMode ? 'bg-gray-700' : 'bg-gray-100']">
                    <div
                      class="h-full rounded-full transition-all"
                      :class="percentOf(selectedCollection.file_count, selectedCollection.max_files) >= 100 ? 'bg-red-500' : 'bg-indigo-500'"
                      :style="{ width: percentOf(selectedCollection.file_count, selectedCollection.max_files) + '%' }"
                    ></div>
                  </div>
                  <div class="flex items-center justify-between text-xs" v-if="(selectedCollection.delivery_count ?? -1) >= 0">
                    <span :class="[mutedTextColor]">{{ t('admin.unifiedManage.deliveryExpire') }}</span>
                    <span :class="[primaryTextClass]">
                      {{ selectedCollection.delivery_used_count ?? 0 }} / {{ selectedCollection.delivery_count }}
                    </span>
                  </div>
                </div>

                <!-- 生命周期：三个独立过期点，各自给时间点与剩余 -->
                <div class="space-y-2">
                  <p class="text-xs font-medium" :class="[mutedTextColor]">{{ t('admin.unifiedManage.detailLifecycle') }}</p>
                  <div
                    v-for="row in collectionLifecycleRows"
                    :key="row.label"
                    class="grid grid-cols-[auto_1fr_auto] items-center gap-2 text-xs"
                  >
                    <span class="w-10 shrink-0" :class="[mutedTextColor]">{{ row.label }}</span>
                    <span class="truncate" :class="[row.expired ? 'text-red-500' : primaryTextClass]">
                      {{ formatExpireAt(row.at, row.style, row.count) }}
                      <span class="opacity-60">· {{ remainingText(row.at, row.style, row.count, row.expired) }}</span>
                    </span>
                    <span
                      class="px-1.5 py-0.5 rounded-full text-[10px] font-medium shrink-0"
                      :class="row.expired
                        ? (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                        : (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700')"
                    >{{ row.expired ? t('admin.unifiedManage.expired') : t('admin.unifiedManage.statusActive') }}</span>
                  </div>
                </div>
              </div>
              <!-- 取件二维码 -->
              <div v-if="selectedCollection.retrieve_code" class="flex flex-col items-center gap-1.5 bg-white p-2 rounded-xl shadow-sm border shrink-0" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
                <QRCode :value="collectionQrValue" :size="120" level="M" />
                <span class="text-[10px]" :class="[mutedTextColor]">{{ t('admin.unifiedManage.qrRetrieve') }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 多文件分享文件查看弹窗 -->
    <div v-if="showMultiFileModal" class="fixed inset-0 z-50">
      <div class="fixed inset-0 bg-black/50 backdrop-blur-sm" @click="showMultiFileModal = false"></div>
      <div class="fixed inset-0 z-10 overflow-y-auto">
        <div class="flex min-h-full items-center justify-center p-4">
          <div class="relative w-full max-w-2xl rounded-2xl shadow-2xl p-6" :class="[isDarkMode ? 'bg-gray-800' : 'bg-white']">
            <div class="flex items-center justify-between mb-4">
              <h3 class="text-lg font-semibold" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ selectedMultiFile?.prefix || t('admin.unifiedManage.multiFileItems') }}
                <span class="inline-flex items-center gap-1 text-xs font-mono px-2 py-0.5 rounded ml-2 align-middle" :class="[isDarkMode ? 'bg-gray-700 text-gray-300' : 'bg-gray-100 text-gray-600']">
                  {{ selectedMultiFile?.code }}
                  <button @click="copyText(selectedMultiFile?.code)" class="hover:text-indigo-500" :title="t('common.copy')"><CopyIcon class="w-3 h-3" /></button>
                  <button v-if="selectedMultiFile" @click="copyFileLink(selectedMultiFile)" class="hover:text-indigo-500" :title="t('admin.unifiedManage.copyLink')"><LinkIcon class="w-3 h-3" /></button>
                </span>
              </h3>
              <div class="flex items-center gap-2">
                <button @click="showMultiFileModal = false" class="p-1 rounded hover:bg-gray-200 dark:hover:bg-gray-700">
                  <svg class="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" /></svg>
                </button>
              </div>
            </div>
            <div class="space-y-2 max-h-96 overflow-y-auto">
              <div v-for="item in multiFileItems" :key="item.id"
                class="flex items-center justify-between p-3 rounded-lg" :class="[isDarkMode ? 'bg-gray-700/50' : 'bg-gray-50']">
                <div class="flex items-center flex-1 min-w-0">
                  <FileIcon class="w-4 h-4 mr-2 flex-shrink-0" :class="[isDarkMode ? 'text-indigo-400' : 'text-indigo-500']" />
                  <div class="min-w-0">
                    <p class="text-sm font-medium truncate" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">{{ item.file_name }}</p>
                    <p class="text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ formatFileSize(item.file_size) }}</p>
                  </div>
                </div>
              </div>
              <div v-if="multiFileItems.length === 0" class="text-center py-8" :class="[isDarkMode ? 'text-gray-500' : 'text-gray-400']">
                {{ t('common.noData') }}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 房间详情弹窗（在后台直接查看，无需跳转首页） -->
    <div v-if="showRoomDetailModal" class="fixed inset-0 z-50">
      <div class="fixed inset-0 bg-black/50 backdrop-blur-sm" @click="showRoomDetailModal = false"></div>
      <div class="fixed inset-0 z-10 overflow-y-auto">
        <div class="flex min-h-full items-center justify-center p-4">
          <div class="relative w-full max-w-md rounded-2xl shadow-2xl p-6" :class="[isDarkMode ? 'bg-gray-800' : 'bg-white']">
            <div class="flex items-center justify-between mb-4">
              <h3 class="text-lg font-semibold flex items-center gap-2" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                <HouseIcon class="w-5 h-5 text-indigo-500" />
                {{ t('admin.unifiedManage.roomDetail') }}
              </h3>
              <button @click="showRoomDetailModal = false" class="p-1 rounded hover:bg-gray-200 dark:hover:bg-gray-700">
                <svg class="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" /></svg>
              </button>
            </div>
            <div class="space-y-2.5 text-sm" v-if="selectedRoom">
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.roomCode') }}</span>
                  <span class="flex items-center gap-1.5 font-mono" :class="[primaryTextClass]">
                    {{ selectedRoom.room_code }}
                    <button @click="copyText(selectedRoom.room_code)" class="text-indigo-500 hover:text-indigo-700" :title="t('common.copy')"><CopyIcon class="w-3.5 h-3.5" /></button>
                    <button @click="copyRoomLink(selectedRoom)" class="text-indigo-500 hover:text-indigo-700" :title="t('admin.unifiedManage.copyLink')"><LinkIcon class="w-3.5 h-3.5" /></button>
                  </span>
                </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.name') }}</span>
                <span :class="[primaryTextClass]">{{ selectedRoom.title || '-' }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.onlineCount') }}</span>
                <span :class="[primaryTextClass]">{{ selectedRoom.online_count }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.maxMembers') }}</span>
                <span :class="[primaryTextClass]">{{ selectedRoom.max_members }}</span>
              </div>
              <!-- 在线/上限进度：一眼看出这个房间是否已经挤满 -->
              <div class="h-1.5 rounded-full overflow-hidden" :class="[isDarkMode ? 'bg-gray-700' : 'bg-gray-100']">
                <div
                  class="h-full rounded-full transition-all"
                  :class="percentOf(selectedRoom.online_count, selectedRoom.max_members) >= 100 ? 'bg-amber-500' : 'bg-indigo-500'"
                  :style="{ width: percentOf(selectedRoom.online_count, selectedRoom.max_members) + '%' }"
                ></div>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.roomSaveMessages') }}</span>
                <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium"
                  :class="selectedRoom.save_messages
                    ? (isDarkMode ? 'bg-indigo-900/40 text-indigo-300' : 'bg-indigo-50 text-indigo-600')
                    : (isDarkMode ? 'bg-gray-800 text-gray-400' : 'bg-gray-100 text-gray-500')"
                >{{ selectedRoom.save_messages ? t('admin.unifiedManage.roomFeatureOn') : t('admin.unifiedManage.roomFeatureOff') }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.roomCacheEnabled') }}</span>
                <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium"
                  :class="selectedRoom.cache_enabled
                    ? (isDarkMode ? 'bg-fuchsia-900/40 text-fuchsia-300' : 'bg-fuchsia-50 text-fuchsia-600')
                    : (isDarkMode ? 'bg-gray-800 text-gray-400' : 'bg-gray-100 text-gray-500')"
                >{{ selectedRoom.cache_enabled ? t('admin.unifiedManage.roomFeatureOn') : t('admin.unifiedManage.roomFeatureOff') }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.messageCount') }}</span>
                <span :class="[primaryTextClass]">{{ selectedRoom.message_count ?? 0 }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.cachedFileCount') }}</span>
                <div class="flex items-center gap-2">
                  <span :class="[primaryTextClass]">{{ selectedRoom.cached_count ?? 0 }}</span>
                  <button
                    v-if="(selectedRoom.cached_count ?? 0) > 0"
                    type="button"
                    @click="openRoomCache(selectedRoom)"
                    class="px-2 py-0.5 rounded-md text-[11px] font-medium bg-fuchsia-600 text-white hover:bg-fuchsia-500 transition-colors"
                  >{{ t('admin.unifiedManage.viewCacheFiles') }}</button>
                </div>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.status') }}</span>
                <span class="flex items-center gap-1.5">
                  <span
                    class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium"
                    :class="selectedRoom.is_expired
                      ? (isDarkMode ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700')
                      : (isDarkMode ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700')"
                  >{{ selectedRoom.is_expired ? t('admin.unifiedManage.expired') : t('admin.unifiedManage.active') }}</span>
                  <!-- 健康度是「为什么标红/标黄」的解释层，悬停看全部原因 -->
                  <span
                    class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium"
                    :class="healthBadgeClass(selectedRoom)"
                    :title="healthReasonText(selectedRoom)"
                  >{{ healthLabel(selectedRoom) }}</span>
                </span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.expireInfo') }}</span>
                <span class="text-right" :class="[primaryTextClass]">
                  {{ formatExpireAt(selectedRoom.expired_at, selectedRoom.expire_style, selectedRoom.expired_count) }}
                  <span class="block text-xs opacity-60">
                    {{ remainingText(selectedRoom.expired_at, selectedRoom.expire_style, selectedRoom.expired_count, selectedRoom.is_expired) }}
                  </span>
                </span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.createdAt') }}</span>
                <span :class="[primaryTextClass]">{{ selectedRoom.displayCreatedAt }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.detailMode') }}</span>
                <span class="font-mono text-xs" :class="[primaryTextClass]">{{ selectedRoom.mode || '-' }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.detailCreatorIp') }}</span>
                <span class="font-mono text-xs" :class="[primaryTextClass]">{{ selectedRoom.creator_ip || '-' }}</span>
              </div>
              <div class="flex items-center justify-between gap-3">
                <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.roomLink') }}</span>
                <span class="text-xs font-mono truncate max-w-[220px]" :class="[mutedTextColor]">
                  {{ buildAppUrl(`/direct/room/${selectedRoom.room_code}`) }}
                </span>
              </div>
              <!-- 房间链接二维码 -->
              <div class="flex justify-center mt-2 bg-white p-2 rounded-xl shadow-sm border shrink-0" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
                <QRCode :value="roomQrValue" :size="128" level="M" />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 房间缓存文件弹窗（后台查看 + 强制清理，落盘文件会删除磁盘数据） -->
    <div v-if="showRoomCacheModal" class="fixed inset-0 z-50 flex items-center justify-center">
      <div class="absolute inset-0 bg-black/50" @click="showRoomCacheModal = false"></div>
      <div
        class="relative w-full max-w-lg mx-4 rounded-2xl shadow-xl border p-4 max-h-[70vh] overflow-y-auto"
        :class="[isDarkMode ? 'bg-gray-900 border-gray-700' : 'bg-white border-gray-200']"
      >
        <div class="flex items-center justify-between mb-3">
          <h3 class="text-sm font-semibold" :class="[primaryTextClass]">
            {{ t('admin.unifiedManage.roomCacheTitle') }}
            <span class="text-xs font-normal" :class="[mutedTextColor]">（{{ selectedRoom?.room_code }}）</span>
          </h3>
          <button @click="showRoomCacheModal = false" class="p-1 rounded-md" :class="[mutedTextColor]">
            <XIcon class="w-4 h-4" />
          </button>
        </div>

        <p v-if="roomCacheLoading" class="text-xs text-center py-6" :class="[mutedTextColor]">
          {{ t('admin.unifiedManage.roomCacheLoading') }}
        </p>
        <p v-else-if="roomCacheFiles.length === 0" class="text-xs text-center py-6" :class="[mutedTextColor]">
          {{ t('admin.unifiedManage.roomCacheEmpty') }}
        </p>
        <ul v-else class="space-y-1.5">
          <li
            v-for="f in roomCacheFiles"
            :key="f.id"
            class="flex items-center gap-2.5 rounded-lg border p-2.5"
            :class="[isDarkMode ? 'border-gray-700 bg-gray-800/60' : 'border-gray-200 bg-white']"
          >
            <div class="min-w-0 flex-1">
              <p class="text-xs font-medium truncate" :class="[primaryTextClass]">{{ f.file_name }}</p>
              <p class="text-[11px]" :class="[mutedTextColor]">
                {{ formatFileSize(f.file_size) }}
                <span v-if="f.uploader_name"> · {{ f.uploader_name }}</span>
                · {{ f.server_cached ? t('admin.unifiedManage.roomCacheOnServer') : t('admin.unifiedManage.roomCachePeerOnly') }}
              </p>
            </div>
            <a
              v-if="f.download_url"
              :href="buildAbsoluteUrl(f.download_url)"
              target="_blank"
              rel="noopener"
              class="px-2 py-1 rounded-md text-[11px] font-medium bg-indigo-600 text-white hover:bg-indigo-500 shrink-0"
            >{{ t('admin.unifiedManage.roomCacheDownload') }}</a>
            <button
              type="button"
              @click="removeRoomCacheFile(f)"
              class="p-1 rounded-md text-red-500 hover:text-red-600 shrink-0"
              :title="t('admin.unifiedManage.roomCacheDelete')"
            >
              <TrashIcon class="w-4 h-4" />
            </button>
          </li>
        </ul>
      </div>
    </div>

    <!-- 文件统一查看弹窗（记录-发件查看弹窗风格：文件/多文件/文本统一） -->
    <div v-if="showFileDetailModal && fileDetail" class="fixed inset-0 z-50">
      <div class="fixed inset-0 bg-black/50 backdrop-blur-sm" @click="showFileDetailModal = false"></div>
      <div class="fixed inset-0 z-10 overflow-y-auto">
        <div class="flex min-h-full items-center justify-center p-4">
          <div class="relative w-full max-w-2xl rounded-2xl shadow-2xl p-6" :class="[isDarkMode ? 'bg-gray-800' : 'bg-white']">
            <div class="flex items-center justify-between mb-4">
              <h3 class="text-lg font-semibold flex items-center gap-2" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                <FileIcon class="w-5 h-5 text-indigo-500" />
                {{ fileDetail.prefix || fileDetail.code }}
                <span class="text-xs font-mono px-2 py-0.5 rounded" :class="[isDarkMode ? 'bg-gray-700 text-gray-300' : 'bg-gray-100 text-gray-600']">
                  {{ fileDetail.code }}
                </span>
              </h3>
              <div class="flex items-center gap-2">
                <button @click="showFileDetailModal = false" class="p-1 rounded hover:bg-gray-200 dark:hover:bg-gray-700">
                  <svg class="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" /></svg>
                </button>
              </div>
            </div>
            <!-- 文本/备注内容（文本分享内容存于 remark 字段） -->
            <pre
              v-if="fileDetail.remark"
              class="max-h-96 overflow-y-auto whitespace-pre-wrap break-words rounded-lg p-4 text-sm leading-relaxed mb-3"
              :class="[isDarkMode ? 'bg-gray-900 text-gray-200' : 'bg-gray-50 text-gray-800']"
            >{{ fileDetail.remark }}</pre>
            <!-- 子文件列表 -->
            <div v-else-if="fileDetail.is_multi_file && fileDetail.file_items?.length" class="space-y-2 max-h-96 overflow-y-auto">
              <div v-for="item in fileDetail.file_items" :key="item.id"
                class="flex items-center justify-between p-3 rounded-lg" :class="[isDarkMode ? 'bg-gray-700/50' : 'bg-gray-50']">
                <div class="flex items-center flex-1 min-w-0">
                  <FileTextIcon class="w-4 h-4 mr-2 flex-shrink-0" :class="[isDarkMode ? 'text-indigo-400' : 'text-indigo-500']" />
                  <div class="min-w-0">
                    <p class="text-sm font-medium truncate" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">{{ item.file_name }}</p>
                    <p class="text-xs" :class="[isDarkMode ? 'text-gray-400' : 'text-gray-500']">{{ formatFileSize(item.file_size) }}</p>
                  </div>
                </div>
              </div>
            </div>
            <div v-else class="text-center py-8 text-sm" :class="[mutedTextColor]">
              {{ t('admin.unifiedManage.fileDetailHint') }}
            </div>
            <!-- 完整数据 + 取件二维码 -->
            <div class="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-4 mt-3 items-center">
              <div class="space-y-2.5 text-sm min-w-0">
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.retrievalCode') }}</span>
                  <span class="flex items-center gap-1.5 font-mono" :class="[primaryTextClass]">
                    {{ fileDetail.code }}
                    <button @click="copyText(fileDetail.code)" class="text-indigo-500 hover:text-indigo-700" :title="t('common.copy')"><CopyIcon class="w-3.5 h-3.5" /></button>
                    <button @click="copyDetailFileLink" class="text-indigo-500 hover:text-indigo-700" :title="t('admin.unifiedManage.copyLink')"><LinkIcon class="w-3.5 h-3.5" /></button>
                  </span>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.copyLink') }}</span>
                  <span class="text-xs font-mono truncate max-w-[220px]" :class="[mutedTextColor]">{{ fileLink(fileDetail.code) }}</span>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('manage.fileManage.headers.size') }}</span>
                  <span :class="[primaryTextClass]">{{ fileDetail.displaySize || formatFileSize(fileDetail.size) }}</span>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.retrievalCount') }}</span>
                  <span :class="[primaryTextClass]">{{ fileDetail.used_count ?? 0 }}</span>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.status') }}</span>
                  <span :class="[isFileExpired(fileDetail) ? 'text-red-500' : 'text-green-500']">{{ isFileExpired(fileDetail) ? t('admin.unifiedManage.expired') : t('admin.unifiedManage.active') }}</span>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('admin.unifiedManage.createdAt') }}</span>
                  <span :class="[primaryTextClass]">{{ fileDetail.displayCreatedAt || '-' }}</span>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <span class="text-xs" :class="[mutedTextColor]">{{ t('manage.fileManage.headers.expiration') }}</span>
                  <span :class="[primaryTextClass]">{{ fileDetail.displayExpiredAt || formatTimestamp(fileDetail.expired_at) || t('send.expiration.units.forever') }}</span>
                </div>
              </div>
              <!-- 取件二维码 -->
              <div class="flex flex-col items-center gap-1.5 bg-white p-2 rounded-xl shadow-sm border shrink-0" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
                <QRCode :value="fileDetailQrValue" :size="120" level="M" />
                <span class="text-[10px]" :class="[mutedTextColor]">{{ t('admin.unifiedManage.qrRetrieve') }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 管理弹窗（设置：文件=备注+过期；收件箱=整箱/投递/取件过期；房间=人员上限+过期） -->
    <div v-if="showManageModal && manageItem" class="fixed inset-0 z-50">
      <div class="fixed inset-0 bg-black/50 backdrop-blur-sm" @click="showManageModal = false"></div>
      <div class="fixed inset-0 z-10 overflow-y-auto">
        <div class="flex min-h-full items-center justify-center p-4">
          <div class="relative w-full max-w-md rounded-2xl shadow-2xl p-6" :class="[isDarkMode ? 'bg-gray-800' : 'bg-white']">
            <div class="flex items-center justify-between mb-4">
              <h3 class="text-lg font-semibold flex items-center gap-2" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                <Settings2Icon class="w-5 h-5 text-indigo-500" />
                {{ manageKind === 'collection' ? t('admin.unifiedManage.manageCollectionTitle') : manageKind === 'room' ? t('admin.unifiedManage.manageRoomTitle') : t('admin.unifiedManage.manageTitle') }}
              </h3>
              <button @click="showManageModal = false" class="p-1 rounded hover:bg-gray-200 dark:hover:bg-gray-700">
                <svg class="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" /></svg>
              </button>
            </div>
            <p class="text-xs mb-4" :class="[mutedTextColor]">{{ t('admin.unifiedManage.manageDesc') }}</p>
            <div class="space-y-2.5 text-sm">
              <!-- 文件：备注编辑（文本分享内容即备注） -->
              <template v-if="manageKind === 'file'">
                <div>
                  <span class="text-xs block mb-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.editRemark') }}</span>
                  <textarea
                    v-model="editRemarkText"
                    rows="3"
                    class="w-full rounded-lg border px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500 outline-none"
                    :class="[isDarkMode ? 'bg-gray-900 border-gray-600 text-white' : 'bg-white border-gray-300 text-gray-900']"
                    :placeholder="t('admin.unifiedManage.remarkPlaceholder')"
                  ></textarea>
                </div>
              </template>
              <!-- 房间：人员上限编辑（不超后台配置） + 功能开关（保存消息/文件缓存） -->
              <template v-else-if="manageKind === 'room'">
                <div>
                  <span class="text-xs block mb-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.editMaxMembers') }}</span>
                  <input
                    v-model.number="editMaxMembersNum"
                    type="number"
                    min="1"
                    :max="maxMembersLimit"
                    class="w-24 rounded-lg border px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500 outline-none"
                    :class="[isDarkMode ? 'bg-gray-900 border-gray-600 text-white' : 'bg-white border-gray-300 text-gray-900']"
                  />
                </div>
                <SettingSwitch
                  :model-value="editSaveMessages"
                  :label="t('admin.unifiedManage.roomSaveMessages')"
                  :enabled-text="t('admin.unifiedManage.roomFeatureOn')"
                  :disabled-text="t('admin.unifiedManage.roomFeatureOff')"
                  @toggle="editSaveMessages = editSaveMessages ? 0 : 1"
                />
                <SettingSwitch
                  :model-value="editCacheEnabled"
                  :label="t('admin.unifiedManage.roomCacheEnabled')"
                  :enabled-text="t('admin.unifiedManage.roomFeatureOn')"
                  :disabled-text="t('admin.unifiedManage.roomFeatureOff')"
                  @toggle="editCacheEnabled = editCacheEnabled ? 0 : 1"
                />
              </template>
            </div>
            <!-- 过期时间编辑（文件/房间：单个；收件箱：整箱/投递/取件） -->
            <div class="pt-3 mt-3 border-t space-y-4" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-100']">
              <template v-if="manageKind === 'collection'">
                <div>
                  <span class="text-xs block mb-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.collectionExpire') }}</span>
                  <ExpirationSelector
                    v-model:expiration-method="editExpireBoxStyle"
                    v-model:expiration-value="editExpireBoxValueStr"
                    :options="expireTypeOptions"
                    :label="null"
                  />
                  <p class="text-xs mt-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.expireAt') }}：{{ expireBoxPreviewText }}</p>
                </div>
                <div>
                  <span class="text-xs block mb-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.deliveryExpire') }}</span>
                  <ExpirationSelector
                    v-model:expiration-method="editExpireDeliverStyle"
                    v-model:expiration-value="editExpireDeliverValueStr"
                    :options="expireTypeOptions"
                    :label="null"
                  />
                  <p class="text-xs mt-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.expireAt') }}：{{ expireDeliverPreviewText }}</p>
                </div>
                <div>
                  <span class="text-xs block mb-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.retrieveExpire') }}</span>
                  <ExpirationSelector
                    v-model:expiration-method="editExpireRetrieveStyle"
                    v-model:expiration-value="editExpireRetrieveValueStr"
                    :options="expireTypeOptions"
                    :label="null"
                  />
                  <p class="text-xs mt-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.expireAt') }}：{{ expireRetrievePreviewText }}</p>
                </div>
              </template>
              <div v-else>
                <span class="text-xs block mb-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.editExpire') }}</span>
                <ExpirationSelector
                  v-model:expiration-method="editExpireStyle"
                  v-model:expiration-value="editExpireValueStr"
                  :options="expireTypeOptions"
                  :label="null"
                />
                <p class="text-xs mt-1.5" :class="[mutedTextColor]">{{ t('admin.unifiedManage.expireAt') }}：{{ expireSinglePreviewText }}</p>
              </div>
            </div>
            <div class="mt-6 flex gap-2">
              <button
                @click="showManageModal = false"
                class="flex-1 px-4 py-2 rounded-lg text-sm font-medium border transition-colors"
                :class="[isDarkMode ? 'border-gray-600 text-gray-300 hover:bg-gray-700' : 'border-gray-300 text-gray-600 hover:bg-gray-100']"
              >{{ t('common.close') }}</button>
              <button
                @click="saveManage"
                :disabled="savingManage || !manageDirty"
                class="flex-1 px-4 py-2 rounded-lg text-sm font-medium text-white bg-indigo-500 hover:bg-indigo-600 disabled:opacity-50 transition-colors"
              >{{ t('admin.unifiedManage.save') }}</button>
            </div>
          </div>
        </div>
      </div>
    </div>
    <!-- ===== 本地文件（data/local）管理弹窗 ===== -->
    <div v-if="showLocalFiles" class="fixed inset-0 z-50">
      <div class="fixed inset-0 bg-black/50 backdrop-blur-sm" @click="showLocalFiles = false"></div>
      <div class="fixed inset-0 flex items-center justify-center p-4">
        <div
          class="w-full max-w-3xl rounded-xl shadow-2xl border overflow-hidden flex flex-col max-h-[80vh]"
          :class="[isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200']"
        >
          <div class="flex items-center justify-between px-5 py-3 border-b" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
            <div class="min-w-0">
              <h3 class="text-base font-semibold" :class="[isDarkMode ? 'text-white' : 'text-gray-900']">
                {{ t('admin.unifiedManage.localFiles') }}
              </h3>
              <p class="text-xs mt-0.5 truncate" :class="[mutedTextColor]">
                data/local{{ localPath ? '/' + localPath : '' }}
              </p>
            </div>
            <button @click="showLocalFiles = false" class="p-1 rounded" :class="[isDarkMode ? 'hover:bg-gray-700' : 'hover:bg-gray-100']">
              <XIcon class="w-4 h-4" />
            </button>
          </div>

          <div class="px-5 py-2 border-b flex items-center gap-3 flex-wrap text-xs" :class="[isDarkMode ? 'border-gray-700' : 'border-gray-200']">
            <button v-if="localPath" @click="loadLocalFiles(localParent)" class="text-indigo-500 hover:text-indigo-700">
              ← {{ t('admin.unifiedManage.localFilesParent') }}
            </button>
            <span :class="[mutedTextColor]">{{ t('admin.unifiedManage.localFilesHint') }}</span>
            <span v-if="localTruncated" class="text-amber-500">{{ t('admin.unifiedManage.localFilesTruncated') }}</span>
          </div>

          <div class="overflow-auto flex-1 custom-scrollbar">
            <table class="min-w-full text-sm">
              <tbody class="divide-y" :class="[isDarkMode ? 'divide-gray-700' : 'divide-gray-100']">
                <tr v-if="localItems.length === 0">
                  <td class="px-5 py-6 text-center text-sm" :class="[mutedTextColor]">
                    {{ localLoading ? t('common.loading') : t('admin.unifiedManage.localFilesEmpty') }}
                  </td>
                </tr>
                <tr v-for="item in localItems" :key="item.path" :class="[isDarkMode ? 'hover:bg-gray-700/50' : 'hover:bg-gray-50']">
                  <td class="px-5 py-2.5">
                    <button
                      v-if="item.type === 'dir'"
                      @click="loadLocalFiles(item.path)"
                      class="flex items-center gap-2 text-indigo-500 hover:text-indigo-700"
                    >
                      <FolderIcon class="w-4 h-4" /> {{ item.name }}
                    </button>
                    <span v-else class="flex items-center gap-2" :class="[isDarkMode ? 'text-gray-200' : 'text-gray-800']">
                      <FileIcon class="w-4 h-4" /> <span class="truncate max-w-[22rem]">{{ item.name }}</span>
                    </span>
                  </td>
                  <td class="px-3 py-2.5 text-xs whitespace-nowrap" :class="[mutedTextColor]">
                    {{ item.type === 'dir' ? '-' : formatFileSize(item.size || 0) }}
                  </td>
                  <td class="px-3 py-2.5 text-xs whitespace-nowrap" :class="[mutedTextColor]">{{ item.ctime || '-' }}</td>
                  <td class="px-5 py-2.5 text-right whitespace-nowrap">
                    <template v-if="item.type === 'file'">
                      <button @click="shareLocalFile(item)" class="text-xs text-indigo-500 hover:text-indigo-700 mr-3">
                        {{ t('admin.unifiedManage.localFilesShare') }}
                      </button>
                      <button @click="removeLocalFile(item)" class="text-xs text-red-500 hover:text-red-700">
                        {{ t('common.delete') }}
                      </button>
                    </template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 后台统一管理：文件 / 收件箱 / 房间 / 审计日志四个 tab 的增删改查与批量操作。
 *
 * ## 为什么合成单页多 tab
 * 这些对象经常要互相跳转查证（从文件查到所属收件箱、从房间查审计记录），
 * 拆成多个路由会反复重建列表、丢失筛选条件；用 TabKey 切换并保留各自状态更顺手。
 * 但四类数据的字段与权限差异大，刻意不合并成一张通用表格，各 tab 独立取数。
 *
 * ## 边界与刻意不做
 * 分享链接/二维码统一走 buildAbsoluteUrl / buildRetrieveUrl（共享域名在这里生效）；
 * 不在前端缓存全量列表，翻页与刷新都重新问后端要。
 */
import { inject, ref, computed, watch, onMounted, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  CopyIcon,
  EyeIcon,
  FileIcon,
  FileTextIcon,
  FolderIcon,
  HouseIcon,
  InboxIcon,
  LinkIcon,
  SearchIcon,
  ScrollTextIcon,
  Settings2Icon,
  TrashIcon,
  XIcon
} from 'lucide-vue-next'
import { useUnifiedAdmin, useClipboard } from '@/composables'
import { useAlertStore } from '@/stores/alertStore'
import { RoomService, AuditService, type AuditLogItem, type AdminRoomCacheFile } from '@/services'
import { useConfirmStore } from '@/stores/confirmStore'
import { useConfigStore } from '@/stores/configStore'
import ThemeDropdown from '@/components/common/ThemeDropdown.vue'
import ExpirationSelector from '@/components/common/ExpirationSelector.vue'
import QuickExtendMenu from '@/components/common/QuickExtendMenu.vue'
import SettingSwitch from '@/components/common/SettingSwitch.vue'
import QRCode from 'qrcode.vue'
import { formatFileSize, formatTimestamp } from '@/utils/common'
import { buildAbsoluteUrl } from '@/utils/share-url'
import { buildAppUrl, buildRetrieveUrl } from '@/utils/share-url'
import type { AdminCollectionItem, CollectionFileItem } from '@/types/collection'
import type { AdminRoomItem } from '@/types/room'

const isDarkMode = inject('isDarkMode') as any
const { t } = useI18n()
const alertStore = useAlertStore()
const confirmStore = useConfirmStore()
const configStore = useConfigStore()
const adminApi = useUnifiedAdmin()
const { copy } = useClipboard()
const mutedTextColor = computed(() => (isDarkMode.value ? 'text-gray-400' : 'text-gray-500'))
const primaryTextClass = computed(() => (isDarkMode.value ? 'text-white' : 'text-gray-900'))

type TabKey = 'files' | 'collections' | 'rooms' | 'audit'

const activeTab = ref<TabKey>('files')
const tabs = [
  { key: 'files' as const, icon: FileIcon },
  { key: 'collections' as const, icon: InboxIcon },
  { key: 'rooms' as const, icon: HouseIcon },
  { key: 'audit' as const, icon: ScrollTextIcon },
]
const tabLabelKey: Record<TabKey, string> = {
  files: 'admin.unifiedManage.fileList',
  collections: 'admin.unifiedManage.collectionList',
  rooms: 'admin.unifiedManage.roomManage',
  audit: 'admin.unifiedManage.auditLog',
}

// 当前搜索关键字（跨 Tab 复用同一输入框）
const currentKeyword = ref('')

const reloadCurrentTab = async () => {
  isRefreshing.value = true
  try {
    if (activeTab.value === 'files') {
      fileParams.value.page = 1
      fileParams.value.keyword = currentKeyword.value
      await loadFiles()
    } else if (activeTab.value === 'collections') {
      collectionParams.value.page = 1
      collectionParams.value.keyword = currentKeyword.value
      await loadCollections()
    } else if (activeTab.value === 'audit') {
      // 审计页的搜索框按"对象标识（取件码/房间码）"过滤，与列表页的关键词语义不同
      auditParams.value.page = 1
      auditParams.value.target_id = currentKeyword.value
      await loadAudit()
    } else {
      roomParams.value.page = 1
      roomParams.value.keyword = currentKeyword.value
      await loadRooms()
    }
  } finally {
    isRefreshing.value = false
  }
}

// 切到房间 Tab 且未加载过时，懒加载列表
watch(activeTab, (tab) => {
  if (tab === 'rooms' && rooms.value.length === 0) loadRooms()
  if (tab === 'collections' && collectionList.value.length === 0) loadCollections()
  if (tab === 'audit' && auditRows.value.length === 0) loadAudit()
  // 预设按 tab 分开存，切 tab 后必须重新拉，否则下拉里还是上一个 tab 的视图名字。
  // 同时清掉选中项：那个 id 属于另一个列表，留着会让「删除预设」删错对象。
  if (tab !== 'audit') {
    presetSelectedId.value = ''
    collectionPresetSelectedId.value = ''
    roomPresetSelectedId.value = ''
    void loadPresets()
  }
})

// 复制文本（经 useClipboard 封装，自动提示）
const copyText = (text: string) => {
  if (!text) return
  void copy(text)
}

// ============ 文件列表 ============
const fileList = ref<any[]>([])
const fileParams = ref({ page: 1, size: 10, total: 0, keyword: '' })
const selectedFileIds = ref<Set<number>>(new Set())
const isRefreshing = ref(false)

// ============ 通用：列排序 / 每页条数 ============
interface SortState { key: string; dir: 1 | -1 }
const toggleSort = (state: Ref<SortState | null>, key: string) => {
  state.value = state.value?.key === key ? { key, dir: (state.value.dir * -1) as 1 | -1 } : { key, dir: 1 }
}
const sortArrow = (state: SortState | null, key: string) =>
  state?.key === key ? (state.dir === 1 ? ' ↑' : ' ↓') : ''
// 模板包装：模板内 ref 自动解包，这里显式传入 Ref 供 toggleSort 更新状态
const sortFilesBy = (key: string) => toggleSort(fileSort, key)
const sortCollectionsBy = (key: string) => toggleSort(collectionSort, key)
const sortRoomsBy = (key: string) => toggleSort(roomSort, key)
const sortList = <T extends Record<string, unknown>>(list: T[], state: SortState | null): T[] => {
  if (!state) return list
  const { key, dir } = state
  return [...list].sort((a, b) => {
    const av = a[key]; const bv = b[key]
    if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * dir
    const at = new Date(av as string).getTime(); const bt = new Date(bv as string).getTime()
    if (!isNaN(at) && !isNaN(bt)) return (at - bt) * dir
    return String(av ?? '').localeCompare(String(bv ?? '')) * dir
  })
}
const pageSizeOptions = computed(() => [
  { value: '10', label: '10' },
  { value: '20', label: '20' },
  { value: '50', label: '50' },
])

/** 审计结果筛选（all = 不过滤） */
const auditResultOptions = computed(() => [
  { value: 'all', label: t('admin.unifiedManage.auditFilterAll') },
  { value: 'success', label: t('admin.unifiedManage.auditResultSuccess') },
  { value: 'failed', label: t('admin.unifiedManage.auditResultFailed') },
  { value: 'denied', label: t('admin.unifiedManage.auditResultDenied') },
])

/** 审计动作筛选，取值与后端 record(action=...) 保持一致 */
const auditActionOptions = computed(() => [
  { value: 'all', label: t('admin.unifiedManage.auditFilterAll') },
  { value: 'upload', label: t('admin.unifiedManage.auditActionUpload') },
  { value: 'retrieve', label: t('admin.unifiedManage.auditActionRetrieve') },
  { value: 'download', label: t('admin.unifiedManage.auditActionDownload') },
  { value: 'delete', label: t('admin.unifiedManage.auditActionDelete') },
  { value: 'login', label: t('admin.unifiedManage.auditActionLogin') },
  { value: 'login_failed', label: t('admin.unifiedManage.auditActionLoginFailed') },
  { value: 'config_update', label: t('admin.unifiedManage.auditActionConfigUpdate') },
  { value: 'room_cache_upload', label: t('admin.unifiedManage.auditActionRoomCacheUpload') },
  { value: 'room_cache_delete', label: t('admin.unifiedManage.auditActionRoomCacheDelete') },
  { value: 'revoke', label: t('admin.unifiedManage.auditActionRevoke') },
  { value: 'expire_update', label: t('admin.unifiedManage.auditActionExpireUpdate') },
  { value: 'admin_update', label: t('admin.unifiedManage.auditActionAdminUpdate') },
  { value: 'file_view_preset_create', label: t('admin.unifiedManage.auditActionPresetCreate') },
  { value: 'file_view_preset_update', label: t('admin.unifiedManage.auditActionPresetUpdate') },
  { value: 'file_view_preset_delete', label: t('admin.unifiedManage.auditActionPresetDelete') },
  { value: 'collection_view_preset_create', label: t('admin.unifiedManage.auditActionCollectionPresetCreate') },
  { value: 'collection_view_preset_update', label: t('admin.unifiedManage.auditActionCollectionPresetUpdate') },
  { value: 'collection_view_preset_delete', label: t('admin.unifiedManage.auditActionCollectionPresetDelete') },
  { value: 'room_view_preset_create', label: t('admin.unifiedManage.auditActionRoomPresetCreate') },
  { value: 'room_view_preset_update', label: t('admin.unifiedManage.auditActionRoomPresetUpdate') },
  { value: 'room_view_preset_delete', label: t('admin.unifiedManage.auditActionRoomPresetDelete') },
])

/**
 * 是否过期：**优先用后端给的判定**（`is_expired` / `status`）。
 *
 * 前端本地算一份是为了兼容旧版后端（未升级 / 响应被缓存），但正常情况下
 * 必须以后端为准：筛选在 SQL 层做、显示在浏览器做，两边口径一旦有毫秒级
 * 时区偏差，就会出现「筛出来是有效、行里显示已过期」这种自相矛盾的列表。
 */
const isFileExpired = (f: any) => {
  if (!f) return false
  if (typeof f.is_expired === 'boolean') return f.is_expired
  if (f.status === 'expired') return true
  if (f.status === 'active') return false
  if (f.expired_at && Number(f.expired_count) < 0) return new Date(f.expired_at).getTime() < Date.now()
  if (Number(f.expired_count) >= 0) return Number(f.expired_count) <= 0
  return false
}

// ============ 健康度：显示与筛选 ============
/** 健康度筛选（单选；空 = 全部）。与状态筛选是「与」关系 */
const healthFilterSel = ref<string>('')
const healthFilterOptions = computed(() => [
  { value: '', label: t('admin.unifiedManage.healthAll') },
  { value: 'attention', label: t('admin.unifiedManage.healthAttention') },
  { value: 'danger', label: t('admin.unifiedManage.healthDanger') },
  { value: 'warning', label: t('admin.unifiedManage.healthWarning') },
  { value: 'expired', label: t('admin.unifiedManage.statusExpired') },
  { value: 'expiring_soon', label: t('admin.unifiedManage.healthExpiringSoon') },
  { value: 'exhausting', label: t('admin.unifiedManage.healthExhausting') },
  { value: 'storage_issue', label: t('admin.unifiedManage.healthStorageIssue') },
  { value: 'never_retrieved', label: t('admin.unifiedManage.healthNeverRetrieved') },
  { value: 'healthy', label: t('admin.unifiedManage.healthHealthy') },
  { value: 'permanent', label: t('admin.unifiedManage.healthPermanent') },
])

/** 全站健康度汇总（默认全 0，等接口回来再填） */
const fileSummary = ref({
  total: 0, active_count: 0, expired_count: 0, text_count: 0, file_count: 0,
  health_attention_count: 0, health_danger_count: 0, health_warning_count: 0,
  health_info_count: 0, healthy_count: 0, permanent_count: 0,
  expiring_soon_count: 0, exhausting_count: 0, storage_issue_count: 0, never_retrieved_count: 0,
})

/** 收件箱 / 房间的汇总：字段各自不同，都只取统计条要用的那几个 */
const collectionSummary = ref({
  total: 0, active_count: 0, expired_count: 0, total_files: 0,
  health_attention_count: 0, health_danger_count: 0, health_warning_count: 0,
  health_info_count: 0, healthy_count: 0, permanent_count: 0,
  expiring_soon_count: 0, delivery_expired_count: 0, retrieve_expired_count: 0,
  full_count: 0, empty_count: 0,
})
const roomSummary = ref({
  total: 0, active_count: 0, expired_count: 0, total_messages: 0, total_cached: 0,
  persisting_count: 0, health_attention_count: 0, health_danger_count: 0,
  health_warning_count: 0, health_info_count: 0, healthy_count: 0,
  permanent_count: 0, expiring_soon_count: 0, exhausting_count: 0, empty_count: 0,
})

const loadFileSummary = async () => {
  try {
    const res = await adminApi.getAdminFileSummary()
    if (res.detail) fileSummary.value = { ...fileSummary.value, ...res.detail }
  } catch {
    // 汇总失败不该挡住列表：统计条退回上一份数据即可（首次则为全 0）
  }
}

const loadCollectionSummary = async () => {
  try {
    const res = await adminApi.getAdminCollectionSummary()
    if (res.detail) collectionSummary.value = { ...collectionSummary.value, ...res.detail }
  } catch {
    // 同上：统计是增强信息，失败不阻断列表
  }
}

const loadRoomSummary = async () => {
  try {
    const res = await adminApi.getAdminRoomSummary()
    if (res.detail) roomSummary.value = { ...roomSummary.value, ...res.detail }
  } catch {
    // 同上
  }
}

// ============ 收件箱 / 房间的健康度筛选 ============
//
// 两个列表与文件列表**共用同一套徽章渲染**（state/severity/reasons），但可选值不同：
// 收件箱有整箱/投递码/取件码三个独立过期点，房间有「次数耗尽」而没有物理文件概念。
// 因此筛选项各写一份，值域必须与后端 COLLECTION_HEALTH_FILTERS / ROOM_HEALTH_FILTERS 对齐。
const collectionHealthSel = ref<string>('')
const collectionHealthFilterOptions = computed(() => [
  { value: '', label: t('admin.unifiedManage.healthAll') },
  { value: 'attention', label: t('admin.unifiedManage.healthAttention') },
  { value: 'danger', label: t('admin.unifiedManage.healthDanger') },
  { value: 'warning', label: t('admin.unifiedManage.healthWarning') },
  { value: 'expired', label: t('admin.unifiedManage.statusExpired') },
  { value: 'expiring_soon', label: t('admin.unifiedManage.healthExpiringSoon') },
  { value: 'delivery_expired', label: t('admin.unifiedManage.healthDeliveryExpired') },
  { value: 'retrieve_expired', label: t('admin.unifiedManage.healthRetrieveExpired') },
  { value: 'permanent', label: t('admin.unifiedManage.healthPermanent') },
  { value: 'healthy', label: t('admin.unifiedManage.healthHealthy') },
])

const roomHealthSel = ref<string>('')
const roomHealthFilterOptions = computed(() => [
  { value: '', label: t('admin.unifiedManage.healthAll') },
  { value: 'attention', label: t('admin.unifiedManage.healthAttention') },
  { value: 'danger', label: t('admin.unifiedManage.healthDanger') },
  { value: 'warning', label: t('admin.unifiedManage.healthWarning') },
  { value: 'expired', label: t('admin.unifiedManage.statusExpired') },
  { value: 'expires_soon', label: t('admin.unifiedManage.healthExpiringSoon') },
  { value: 'exhausting', label: t('admin.unifiedManage.healthExhausting') },
  { value: 'permanent', label: t('admin.unifiedManage.healthPermanent') },
  { value: 'healthy', label: t('admin.unifiedManage.healthHealthy') },
])

/** 切换收件箱健康度：回到第一页并清掉预设选中（当前视图已不等于那个预设） */
const onCollectionHealthChange = (value: string) => {
  collectionHealthSel.value = value
  collectionParams.value.page = 1
  collectionPresetSelectedId.value = ''
  void loadCollections()
}

const onRoomHealthChange = (value: string) => {
  roomHealthSel.value = value
  roomParams.value.page = 1
  roomPresetSelectedId.value = ''
  void loadRooms()
}

/** 工具栏共用一个健康度下拉，按当前 tab 分派（三个 tab 的取值域不同） */
const onHealthFilterChangeByTab = (value: string) => {
  if (activeTab.value === 'collections') return onCollectionHealthChange(value)
  if (activeTab.value === 'rooms') return onRoomHealthChange(value)
  onHealthFilterChange(value)
}

const onHealthFilterChange = (value: string) => {
  healthFilterSel.value = value
  fileParams.value.page = 1
  presetSelectedId.value = ''
  void loadFiles()
}

/** 统计条上的「需关注」是一个快捷入口，等价于选中 attention 筛选 */
const applyHealthFilter = (value: string) => {
  onHealthFilterChange(value)
}

/** 健康度徽章文案：state 优先（过期/永久/存储异常），否则按 severity 说"需关注" */
const healthLabel = (f: any) => {
  const state = f?.health_state
  if (state === 'expired') return t('admin.unifiedManage.healthExpired')
  if (state === 'permanent') return t('admin.unifiedManage.healthPermanent')
  if (state === 'storage_incomplete') return t('admin.unifiedManage.healthStorageIncomplete')
  const severity = f?.health_severity
  if (severity === 'danger') return t('admin.unifiedManage.healthDanger')
  if (severity === 'warning') return t('admin.unifiedManage.healthWarning')
  // info 在文件里是「长期没人取」，在收件箱/房间里是「建了一直没用」，
  // 用一句中性的「待观察」同时覆盖两者，避免文案在三个 tab 里各说各话
  if (severity === 'info') return t('admin.unifiedManage.healthInfo')
  return t('admin.unifiedManage.healthHealthy')
}

/** 徽章配色：danger 红 / warning 琥珀 / info 蓝 / success 绿 */
const healthBadgeClass = (f: any) => {
  const severity = f?.health_severity
  if (severity === 'danger') {
    return isDarkMode.value ? 'bg-red-900/30 text-red-400' : 'bg-red-100 text-red-700'
  }
  if (severity === 'warning') {
    return isDarkMode.value ? 'bg-amber-900/30 text-amber-400' : 'bg-amber-100 text-amber-700'
  }
  if (severity === 'info') {
    return isDarkMode.value ? 'bg-sky-900/30 text-sky-400' : 'bg-sky-100 text-sky-700'
  }
  return isDarkMode.value ? 'bg-green-900/30 text-green-400' : 'bg-green-100 text-green-700'
}

/** 悬停提示：把后端 reasons 翻成人话，多个原因用「、」连接 */
const healthReasonText = (f: any) => {
  const map: Record<string, string> = {
    expired: t('admin.unifiedManage.healthExpired'),
    expires_soon: t('admin.unifiedManage.healthExpiringSoon'),
    exhausting: t('admin.unifiedManage.healthExhausting'),
    never_retrieved: t('admin.unifiedManage.healthNeverRetrieved'),
    storage_metadata_incomplete: t('admin.unifiedManage.healthStorageIncomplete'),
    permanent: t('admin.unifiedManage.healthPermanent'),
    // 收件箱专属：三个独立过期点 + 满箱 + 建箱后无人投递
    delivery_expired: t('admin.unifiedManage.healthDeliveryExpired'),
    retrieve_expired: t('admin.unifiedManage.healthRetrieveExpired'),
    full: t('admin.unifiedManage.healthFull'),
    empty: t('admin.unifiedManage.healthEmpty'),
  }
  const reasons: string[] = Array.isArray(f?.health_reasons) ? f.health_reasons : []
  const text = reasons.map((r) => map[r] || r).join('、')
  return text || t('admin.unifiedManage.healthHealthyHint')
}

// ============ 列表视图预设（文件 / 收件箱 / 房间各一份）============
//
// 三份独立而不是一份带 target 字段：预设的取值域不同（文件有 storage_issue，
// 房间有 exhausting），混在一份里套用时必然出现「这个条件对我没意义」的静默忽略。
// 后端也按 target 分了三个 KeyValue 键，前端与之对齐。
interface PresetItem { id: string; name: string; filters?: Record<string, string> }

const viewPresets = ref<PresetItem[]>([])
const collectionPresets = ref<PresetItem[]>([])
const roomPresets = ref<PresetItem[]>([])

const presetSelectedId = ref('')
const collectionPresetSelectedId = ref('')
const roomPresetSelectedId = ref('')

const presetFormOpen = ref(false)
const presetNameDraft = ref('')

/** 当前 tab 的预设列表 / 选中项（模板统一用这两个，避免三份 v-if 分支） */
const currentPresets = computed(() => {
  if (activeTab.value === 'collections') return collectionPresets.value
  if (activeTab.value === 'rooms') return roomPresets.value
  return viewPresets.value
})

const currentPresetSelectedId = computed({
  get: () => {
    if (activeTab.value === 'collections') return collectionPresetSelectedId.value
    if (activeTab.value === 'rooms') return roomPresetSelectedId.value
    return presetSelectedId.value
  },
  set: (value: string) => {
    if (activeTab.value === 'collections') collectionPresetSelectedId.value = value
    else if (activeTab.value === 'rooms') roomPresetSelectedId.value = value
    else presetSelectedId.value = value
  },
})

/** 当前 tab 的健康度筛选值（预设套用时按 tab 落到各自的 ref） */
const currentHealthSel = computed(() => {
  if (activeTab.value === 'collections') return collectionHealthSel.value
  if (activeTab.value === 'rooms') return roomHealthSel.value
  return healthFilterSel.value
})

const presetOptions = computed(() => [
  { value: '', label: t('admin.unifiedManage.viewPresetNone') },
  ...currentPresets.value.map((p) => ({ value: p.id, label: p.name })),
])

/** 拉取当前 tab 的预设（三个接口各自独立，互不阻塞） */
const loadPresets = async () => {
  try {
    if (activeTab.value === 'collections') {
      const res = await adminApi.getCollectionViewPresets()
      collectionPresets.value = res.detail?.items || []
    } else if (activeTab.value === 'rooms') {
      const res = await adminApi.getRoomViewPresets()
      roomPresets.value = res.detail?.items || []
    } else {
      const res = await adminApi.getFileViewPresets()
      viewPresets.value = res.detail?.items || []
    }
  } catch {
    // 预设读取失败不影响列表使用
  }
}

const openPresetForm = () => {
  presetFormOpen.value = true
  presetNameDraft.value = ''
}

/** 当前筛选快照 —— 预设只存筛选项，不存页码（存页码会套用到一个空页上） */
const currentFilterSnapshot = () => ({
  keyword: currentKeyword.value,
  status: statusQueryParam.value,
  health: currentHealthSel.value,
  // 排序只对文件列表有意义：收件箱/房间的列排序是前端对当前页做的本地排序，
  // 后端不执行，存进预设会让用户以为「套用后就按那个排」。
  ...(activeTab.value === 'files'
    ? { sort_by: fileSort.value?.key || 'created_at', sort_order: fileSort.value?.dir === 1 ? 'asc' : 'desc' }
    : {}),
})

const confirmSavePreset = async () => {
  const name = presetNameDraft.value.trim()
  if (!name) return
  const payload = { name, filters: currentFilterSnapshot() }
  try {
    if (activeTab.value === 'collections') {
      const res = await adminApi.saveCollectionViewPreset(payload)
      collectionPresetSelectedId.value = res.detail?.id || ''
    } else if (activeTab.value === 'rooms') {
      const res = await adminApi.saveRoomViewPreset(payload)
      roomPresetSelectedId.value = res.detail?.id || ''
    } else {
      const res = await adminApi.saveFileViewPreset(payload)
      presetSelectedId.value = res.detail?.id || ''
    }
    presetFormOpen.value = false
    await loadPresets()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.presetSaveFailed'), 'error')
  }
}

const applyPreset = (id: string) => {
  currentPresetSelectedId.value = id
  if (!id) return
  const preset = currentPresets.value.find((p) => p.id === id)
  if (!preset?.filters) return
  const f = preset.filters
  currentKeyword.value = f.keyword || ''
  statusFilterSel.value = f.status ? String(f.status).split(',').filter(Boolean) : []

  if (activeTab.value === 'collections') {
    collectionHealthSel.value = f.health || ''
    collectionParams.value.page = 1
    collectionParams.value.keyword = currentKeyword.value
    void loadCollections()
    return
  }
  if (activeTab.value === 'rooms') {
    roomHealthSel.value = f.health || ''
    roomParams.value.page = 1
    roomParams.value.keyword = currentKeyword.value
    void loadRooms()
    return
  }
  healthFilterSel.value = f.health || ''
  fileSort.value = f.sort_by ? { key: f.sort_by, dir: f.sort_order === 'asc' ? 1 : -1 } : null
  fileParams.value.page = 1
  fileParams.value.keyword = currentKeyword.value
  void loadFiles()
}

const removePreset = async () => {
  const id = currentPresetSelectedId.value
  if (!id) return
  try {
    if (activeTab.value === 'collections') await adminApi.deleteCollectionViewPreset(id)
    else if (activeTab.value === 'rooms') await adminApi.deleteRoomViewPreset(id)
    else await adminApi.deleteFileViewPreset(id)
    currentPresetSelectedId.value = ''
    await loadPresets()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.presetDeleteFailed'), 'error')
  }
}

// ============ 本地文件（data/local）============
const showLocalFiles = ref(false)
const localPath = ref('')
const localParent = ref('')
const localItems = ref<Array<{ name: string; path: string; type: 'dir' | 'file'; size: number | null; ctime: string | null }>>([])
const localTruncated = ref(false)
const localLoading = ref(false)

const loadLocalFiles = async (path = '') => {
  localLoading.value = true
  try {
    const res = await adminApi.listLocalFiles(path)
    if (res.detail) {
      localPath.value = res.detail.path || ''
      localParent.value = res.detail.parent || ''
      localItems.value = res.detail.items || []
      localTruncated.value = Boolean(res.detail.truncated)
    }
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.localFilesLoadFailed'), 'error')
  } finally {
    localLoading.value = false
  }
}

const openLocalFiles = () => {
  showLocalFiles.value = true
  void loadLocalFiles(localPath.value)
}

/**
 * 生成分享：默认「1 天后过期」。
 *
 * 刻意不在这里做过期选择器：这是一次性运维动作，点多两次反而增加误操作；
 * 需要别的有效期可在生成后到文件列表里改（那里有完整的过期编辑）。
 */
const shareLocalFile = async (item: { path: string; name: string }) => {
  try {
    const res = await adminApi.shareLocalFile({
      filename: item.path,
      expire_style: 'day',
      expire_value: 1,
      remark: '',
    })
    const code = res.detail?.code || ''
    alertStore.showAlert(t('admin.unifiedManage.localFilesShareSuccess', { code }), 'success')
    await loadFiles()
    void loadFileSummary()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.localFilesShareFailed'), 'error')
  }
}

const removeLocalFile = async (item: { path: string; name: string }) => {
  if (!await confirmStore.confirm({ message: t('admin.unifiedManage.localFilesDeleteConfirm', { name: item.name }) })) return
  try {
    await adminApi.deleteLocalFile(item.path)
    await loadLocalFiles(localPath.value)
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.localFilesDeleteFailed'), 'error')
  }
}

const allFilesSelected = computed(
  () => fileList.value.length > 0 && fileList.value.every((f) => selectedFileIds.value.has(f.id))
)

const toggleSelectFile = (id: number) => {
  const next = new Set(selectedFileIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedFileIds.value = next
}

const toggleSelectAllFiles = () => {
  const next = new Set(selectedFileIds.value)
  if (allFilesSelected.value) {
    fileList.value.forEach((f) => next.delete(f.id))
  } else {
    fileList.value.forEach((f) => next.add(f.id))
  }
  selectedFileIds.value = next
}

const loadFiles = async () => {
  try {
    const res = await adminApi.getAdminFileList({
      ...fileParams.value,
      status: statusQueryParam.value,
      health: healthFilterSel.value,
    })
    if (res.detail) {
      // 删空最后一页后回退页码，否则会停在空白页（total 已减但 page 没变）
      const total = Number(res.detail.total || 0)
      const maxPage = Math.max(1, Math.ceil(total / fileParams.value.size))
      if (fileParams.value.page > maxPage) {
        fileParams.value.page = maxPage
        await loadFiles()
        return
      }
      fileList.value = (res.detail.data || []).map((f: any) => ({
        ...f,
        displaySize: formatFileSize(f.size),
        displayExpiredAt: f.expire_style === 'count'
          ? `${f.expired_count}${t('common.times')}`
          : f.expired_at ? formatTimestamp(f.expired_at) : t('send.expiration.units.forever'),
        displayCreatedAt: f.created_at ? formatTimestamp(f.created_at) : '-',
      }))
      fileParams.value.total = total
    }
  } catch {
    alertStore.showAlert(t('manage.fileManage.loadFileListFailed'), 'error')
  }
}

const deleteFile = async (id: number) => {
  if (!await confirmStore.confirm({ message: t('manage.fileManage.deleteConfirm') })) return
  try {
    await adminApi.deleteAdminFile(id)
    selectedFileIds.value.delete(id)
    await loadFiles()
    void loadFileSummary()
  } catch {
    alertStore.showAlert(t('manage.fileManage.deleteFailed'), 'error')
  }
}

const batchDeleteFiles = async () => {
  const ids = [...selectedFileIds.value]
  if (ids.length === 0) return
  if (!await confirmStore.confirm({ message: t('manage.fileManage.deleteConfirm') })) return
  try {
    await Promise.all(ids.map((id) => adminApi.deleteAdminFile(id)))
    selectedFileIds.value = new Set()
    await loadFiles()
    void loadFileSummary()
  } catch {
    alertStore.showAlert(t('manage.fileManage.deleteFailed'), 'error')
  }
}

// ============ 文件列表增强：状态筛选 / 排序 / 复制链接 / 批量 / 查看 / 延长 / 管理 ============
/** 状态筛选（多选下拉，置于搜索按钮前；选择后逗号拼接作为查询条件携带到后端） */
const statusFilterSel = ref<string[]>([])
const statusFilterOptions = computed(() => [
  { value: 'active', label: t('admin.unifiedManage.statusActive') },
  { value: 'expired', label: t('admin.unifiedManage.statusExpired') },
])
/** 状态查询参数：多选逗号分隔（空或两者都选=全部） */
const statusQueryParam = computed(() => statusFilterSel.value.join(','))

const fileSort = ref<SortState | null>(null)
const visibleFileList = computed(() => sortList(fileList.value, fileSort.value))
const fileTotalSize = computed(() => fileList.value.reduce((s, f) => s + (Number(f.size) || 0), 0))
const fileTotalUsed = computed(() => fileList.value.reduce((s, f) => s + (Number(f.used_count) || 0), 0))
const onFilePageSize = (v: string) => {
  fileParams.value.size = Number(v)
  fileParams.value.page = 1
  void loadFiles()
}

// ============ 文件统一查看弹窗（记录-发件查看弹窗风格：文件/多文件/文本统一） ============
const showFileDetailModal = ref(false)
const fileDetail = ref<any>(null)
const showFileDetail = (file: any) => {
  fileDetail.value = file
  showFileDetailModal.value = true
}
const copyDetailFileLink = async () => {
  if (!fileDetail.value) return
  await copy(fileLink(fileDetail.value.code), { successMsg: t('admin.unifiedManage.linkCopied') })
}
/** 文件查看弹窗：取件二维码 */
const fileDetailQrValue = computed(() =>
  fileDetail.value?.code ? buildRetrieveUrl(fileDetail.value.code) : ''
)

// 收件箱查看弹窗：取件码二维码
const collectionQrValue = computed(() =>
  selectedCollection.value?.retrieve_code ? buildRetrieveUrl(selectedCollection.value.retrieve_code) : ''
)

/**
 * 收件箱详情的生命周期三行（整箱 / 投递码 / 取件码）。
 *
 * 放在 computed 而不是模板内联数组：内联写法每次渲染都会重建对象、且 `row.style`
 * 这类联合类型在 vue-tsc 下推断成 string 后传给剩余时长函数会报错。
 */
const collectionLifecycleRows = computed(() => {
  const col = selectedCollection.value
  if (!col) return []
  const remainingDeliveries =
    (col.delivery_count ?? -1) >= 0
      ? (col.delivery_count ?? 0) - (col.delivery_used_count ?? 0)
      : undefined
  return [
    {
      label: t('admin.unifiedManage.collectionExpire'),
      at: col.expired_at,
      style: col.expire_style,
      expired: col.is_expired,
      count: undefined as number | undefined,
    },
    {
      label: t('admin.unifiedManage.deliveryExpire'),
      at: col.delivery_expired_at,
      style: col.delivery_expire_style,
      expired: col.is_delivery_expired,
      count: remainingDeliveries,
    },
    {
      label: t('admin.unifiedManage.retrieveExpire'),
      at: col.retrieve_expired_at,
      style: col.retrieve_expire_style,
      expired: col.is_retrieve_expired,
      count: undefined as number | undefined,
    },
  ]
})
// 房间查看弹窗：房间链接二维码
const roomQrValue = computed(() =>
  selectedRoom.value?.room_code ? buildAppUrl(`/direct/room/${selectedRoom.value.room_code}`) : ''
)

// ============ 管理弹窗（设置：文件/收件箱/房间 可编辑项） ============
const showManageModal = ref(false)
const manageKind = ref<'file' | 'collection' | 'room'>('file')
const manageItem = ref<any>(null)
/** 编辑备注（文件）/ 人员上限（房间）草稿 */
const editRemarkText = ref('')
const editMaxMembersNum = ref(10)
/** 房间功能开关草稿（0/1）：保存消息 / 文件缓存 */
const editSaveMessages = ref(0)
const editCacheEnabled = ref(0)
const savingManage = ref(false)
/** 管理弹窗：过期时间编辑（ExpirationSelector 字符串数值） */
const editExpireStyle = ref('day')
const editExpireValueStr = ref('1')
/** 收件箱三码各自过期：整箱 / 投递 / 取件 */
const editExpireBoxStyle = ref('day')
const editExpireBoxValueStr = ref('1')
const editExpireDeliverStyle = ref('day')
const editExpireDeliverValueStr = ref('1')
const editExpireRetrieveStyle = ref('day')
const editExpireRetrieveValueStr = ref('1')
/** 过期类型选项（创建时可选的类型） */
const expireTypeOptions = computed(() => [
  { value: 'day', label: t('admin.unifiedManage.extendDay') },
  { value: 'hour', label: t('admin.unifiedManage.extendHour') },
  { value: 'minute', label: t('admin.unifiedManage.extendMinute') },
  { value: 'count', label: t('admin.unifiedManage.extendCount') },
  { value: 'forever', label: t('admin.unifiedManage.extendForever') },
])
/** 过期时间直接展示：从创建时间起算（与后端重设一致）→ 到期日期；次数型 → 次数；永久 → 永久 */
const expireAtPreview = (style: string, valueStr: string): string => {
  if (style === 'forever') return t('send.expiration.units.forever')
  const value = parseInt(valueStr) || 0
  if (value <= 0) return '-'
  if (style === 'count') return `${value}${t('common.times')}`
  const base = manageItem.value?.created_at ? new Date(manageItem.value.created_at).getTime() : Date.now()
  const ms: Record<string, number> = { day: 86400000, hour: 3600000, minute: 60000 }
  return formatTimestamp(new Date(base + (ms[style] || 86400000) * value).toISOString())
}
const expireSinglePreviewText = computed(() => expireAtPreview(editExpireStyle.value, editExpireValueStr.value))
const expireBoxPreviewText = computed(() => expireAtPreview(editExpireBoxStyle.value, editExpireBoxValueStr.value))
const expireDeliverPreviewText = computed(() => expireAtPreview(editExpireDeliverStyle.value, editExpireDeliverValueStr.value))
const expireRetrievePreviewText = computed(() => expireAtPreview(editExpireRetrieveStyle.value, editExpireRetrieveValueStr.value))
/** 是否有未保存的修改（控制底部保存按钮可用性） */
const manageDirty = computed(() => {
  const item = manageItem.value
  if (!item) return false
  if (manageKind.value === 'file') {
    return editRemarkText.value !== (item.remark || '') ||
      editExpireStyle.value !== (item.expire_style || 'day') ||
      editExpireValueStr.value !== String(item.expire_value ?? 1)
  }
  if (manageKind.value === 'collection') {
    return editExpireBoxStyle.value !== (item.expire_style || 'day') ||
      editExpireBoxValueStr.value !== String(item.expire_value ?? 1) ||
      editExpireDeliverStyle.value !== (item.delivery_expire_style || 'day') ||
      editExpireDeliverValueStr.value !== String(item.delivery_expire_value ?? 1) ||
      editExpireRetrieveStyle.value !== (item.retrieve_expire_style || 'day') ||
      editExpireRetrieveValueStr.value !== String(item.retrieve_expire_value ?? 1)
  }
  return editMaxMembersNum.value !== (Number(item.max_members) || 10) ||
    editSaveMessages.value !== (item.save_messages ? 1 : 0) ||
    editCacheEnabled.value !== (item.cache_enabled ? 1 : 0) ||
    editExpireStyle.value !== (item.expire_style || 'day') ||
    editExpireValueStr.value !== String(item.expire_value ?? 1)
})
const openManage = (kind: 'file' | 'collection' | 'room', item: any) => {
  manageKind.value = kind
  manageItem.value = item
  editRemarkText.value = item?.remark || ''
  editMaxMembersNum.value = Number(item?.max_members) || 10
  editSaveMessages.value = item?.save_messages ? 1 : 0
  editCacheEnabled.value = item?.cache_enabled ? 1 : 0
  // 过期编辑默认值：文件/房间 → 主过期；收件箱 → 整箱/投递/取件
  if (kind === 'collection') {
    editExpireBoxStyle.value = item?.expire_style || 'day'
    editExpireBoxValueStr.value = String(item?.expire_value ?? 1)
    editExpireDeliverStyle.value = item?.delivery_expire_style || 'day'
    editExpireDeliverValueStr.value = String(item?.delivery_expire_value ?? 1)
    editExpireRetrieveStyle.value = item?.retrieve_expire_style || 'day'
    editExpireRetrieveValueStr.value = String(item?.retrieve_expire_value ?? 1)
  } else {
    editExpireStyle.value = item?.expire_style || 'day'
    editExpireValueStr.value = String(item?.expire_value ?? 1)
  }
  showManageModal.value = true
}
/** 房间人员上限最大值（后台配置） */
const maxMembersLimit = computed(() => {
  const n = Number(configStore.config.defaultMaxMembers) || 10
  return n > 0 ? n : 10
})
/** 统一保存：备注/人员上限/过期时间 一次提交 */
const saveManage = async () => {
  const item = manageItem.value
  if (!item || savingManage.value || !manageDirty.value) return
  savingManage.value = true
  try {
    if (manageKind.value === 'file') {
      const style = editExpireStyle.value
      const value = Number(editExpireValueStr.value) || 1
      await adminApi.saveAdminFileExpire(item.id, style, value)
      item.expire_style = style; item.expire_value = value
      if (editRemarkText.value !== (item.remark || '')) {
        await adminApi.updateAdminFile(item.id, editRemarkText.value)
        item.remark = editRemarkText.value
      }
    } else if (manageKind.value === 'collection') {
      const pairs: Array<[string, string, number]> = [
        ['manage', editExpireBoxStyle.value, Number(editExpireBoxValueStr.value) || 1],
        ['deliver', editExpireDeliverStyle.value, Number(editExpireDeliverValueStr.value) || 1],
        ['retrieve', editExpireRetrieveStyle.value, Number(editExpireRetrieveValueStr.value) || 1],
      ]
      for (const [target, style, value] of pairs) {
        await adminApi.saveAdminCollectionExpire(item.id, style, value, target)
      }
      item.expire_style = editExpireBoxStyle.value; item.expire_value = Number(editExpireBoxValueStr.value) || 1
      item.delivery_expire_style = editExpireDeliverStyle.value; item.delivery_expire_value = Number(editExpireDeliverValueStr.value) || 1
      item.retrieve_expire_style = editExpireRetrieveStyle.value; item.retrieve_expire_value = Number(editExpireRetrieveValueStr.value) || 1
    } else {
      const style = editExpireStyle.value
      const value = Number(editExpireValueStr.value) || 1
      await adminApi.saveAdminRoomExpire(item.id, style, value)
      item.expire_style = style; item.expire_value = value
      // 人员上限 + 功能开关（保存消息/文件缓存）合并为一次 PATCH 提交
      const payload: { max_members?: number; save_messages?: number; cache_enabled?: number } = {}
      const members = Math.max(1, Math.min(Number(editMaxMembersNum.value) || 1, maxMembersLimit.value))
      if (members !== (Number(item.max_members) || 10)) {
        payload.max_members = members
        editMaxMembersNum.value = members
      }
      if (editSaveMessages.value !== (item.save_messages ? 1 : 0)) {
        payload.save_messages = editSaveMessages.value
      }
      if (editCacheEnabled.value !== (item.cache_enabled ? 1 : 0)) {
        payload.cache_enabled = editCacheEnabled.value
      }
      if (Object.keys(payload).length > 0) {
        await adminApi.updateAdminRoom(item.id, payload)
        if (payload.max_members !== undefined) item.max_members = payload.max_members
        if (payload.save_messages !== undefined) item.save_messages = !!payload.save_messages
        if (payload.cache_enabled !== undefined) item.cache_enabled = !!payload.cache_enabled
      }
    }
    alertStore.showAlert(t('admin.unifiedManage.saved'), 'success')
    reloadAll()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.saveFailed'), 'error')
  } finally {
    savingManage.value = false
  }
}

/** 取件链接（与首页取件一致：/?code=xxx） */
const fileLink = (code: string) => buildRetrieveUrl(code)

const copyFileLink = async (file: any) => {
  await copy(fileLink(file.code), { successMsg: t('admin.unifiedManage.linkCopied') })
}
const batchCopyFileLinks = async () => {
  const links = [...selectedFileIds.value]
    .map((id) => fileList.value.find((f) => f.id === id))
    .filter(Boolean)
    .map((f: any) => fileLink(f.code))
    .join('\n')
  if (!links) return
  await copy(links, { successMsg: t('admin.unifiedManage.exportSuccess', { count: selectedFileIds.value.size }) })
}
const batchCopyFileCodes = async () => {
  const codes = [...selectedFileIds.value]
    .map((id) => fileList.value.find((f) => f.id === id))
    .filter(Boolean)
    .map((f: any) => f.code)
    .join('\n')
  if (!codes) return
  await copy(codes, { successMsg: t('admin.unifiedManage.exportSuccess', { count: selectedFileIds.value.size }) })
}

// 多文件查看弹窗
const showMultiFileModal = ref(false)
const selectedMultiFile = ref<any>(null)
const multiFileItems = ref<Array<{ id: number; file_name: string; file_size: number }>>([])

// ============ 收件箱列表 ============
const collectionList = ref<AdminCollectionItem[]>([])
const collectionParams = ref({ page: 1, size: 10, total: 0, keyword: '' })
const selectedCollectionIds = ref<Set<number>>(new Set())
const collectionSort = ref<SortState | null>(null)

const visibleCollectionList = computed(() => {
  return sortList(collectionList.value, collectionSort.value)
})
const allCollectionsSelected = computed(
  () => collectionList.value.length > 0 && collectionList.value.every((c) => selectedCollectionIds.value.has(c.id))
)
const toggleSelectCollection = (id: number) => {
  const next = new Set(selectedCollectionIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedCollectionIds.value = next
}
const toggleSelectAllCollections = () => {
  const next = new Set(selectedCollectionIds.value)
  if (allCollectionsSelected.value) collectionList.value.forEach((c) => next.delete(c.id))
  else collectionList.value.forEach((c) => next.add(c.id))
  selectedCollectionIds.value = next
}
const onCollectionPageSize = (v: string) => {
  collectionParams.value.size = Number(v)
  collectionParams.value.page = 1
  void loadCollections()
}
const batchDeleteCollections = async () => {
  const ids = [...selectedCollectionIds.value]
  if (ids.length === 0) return
  if (!await confirmStore.confirm({ message: t('admin.unifiedManage.deleteConfirm') })) return
  try {
    await Promise.all(ids.map((id) => adminApi.deleteCollection(id)))
    selectedCollectionIds.value = new Set()
    await loadCollections()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.deleteFailed'), 'error')
  }
}
const batchCopyCollectionCodes = async () => {
  const codes = [...selectedCollectionIds.value]
    .map((id) => collectionList.value.find((c) => c.id === id))
    .filter(Boolean)
    .map((c: any) => c.retrieve_code || c.collection_code)
    .filter(Boolean)
    .join('\n')
  if (!codes) return
  await copy(codes, { successMsg: t('admin.unifiedManage.exportSuccess', { count: selectedCollectionIds.value.size }) })
}

const showFilesModal = ref(false)
const selectedCollection = ref<AdminCollectionItem | null>(null)
const collectionFiles = ref<CollectionFileItem[]>([])

const loadCollections = async () => {
  try {
    const res = await adminApi.getAdminCollectionList({
      ...collectionParams.value,
      status: statusQueryParam.value,
      health: collectionHealthSel.value,
    })
    if (res.detail) {
      const total = Number(res.detail.total || 0)
      const maxPage = Math.max(1, Math.ceil(total / collectionParams.value.size))
      if (collectionParams.value.page > maxPage) {
        collectionParams.value.page = maxPage
        await loadCollections()
        return
      }
      collectionList.value = ((res.detail.data || []) as any[]).map((c) => ({
        ...c,
        displayCreatedAt: c.created_at ? formatTimestamp(c.created_at) : '-',
      }))
      collectionParams.value.total = total
    }
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.loadFailed'), 'error')
  }
}

const deleteCollection = async (id: number) => {
  if (!await confirmStore.confirm({ message: t('admin.unifiedManage.deleteConfirm') })) return
  try {
    await adminApi.deleteCollection(id)
    await loadCollections()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.deleteFailed'), 'error')
  }
}

const showCollectionFiles = async (col: AdminCollectionItem) => {
  selectedCollection.value = col
  try {
    const res = await adminApi.getAdminCollectionFiles(col.id)
    collectionFiles.value = res.detail || []
    showFilesModal.value = true
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.loadFilesFailed'), 'error')
  }
}

// 收件箱链接：管理 / 投递 / 取件（与收件箱页面一致）
const collectionManageLink = (col: AdminCollectionItem) => buildAppUrl(`/collection/manage/${col.collection_code}`)
const collectionDeliveryLink = (col: AdminCollectionItem) => buildRetrieveUrl(col.delivery_code)
const collectionRetrieveLink = (col: AdminCollectionItem) => buildRetrieveUrl(col.retrieve_code)

const copyCollectionManageLink = async (col: AdminCollectionItem) => {
  await copy(collectionManageLink(col), { successMsg: t('admin.unifiedManage.linkCopied') })
}
const copyCollectionDeliveryLink = async (col: AdminCollectionItem | null) => {
  if (!col) return
  await copy(collectionDeliveryLink(col), { successMsg: t('admin.unifiedManage.linkCopied') })
}
const copyCollectionRetrieveLink = async (col: AdminCollectionItem | null) => {
  if (!col || !col.retrieve_code) return
  await copy(collectionRetrieveLink(col), { successMsg: t('admin.unifiedManage.linkCopied') })
}

// ============ 房间列表（聊天/传输/直连合并为统一房间） ============
const rooms = ref<AdminRoomItem[]>([])
const roomParams = ref({ page: 1, size: 10, total: 0, keyword: '' })
const selectedRoomIds = ref<Set<number>>(new Set())
const roomSort = ref<SortState | null>(null)

const visibleRoomList = computed(() => {
  return sortList(rooms.value, roomSort.value)
})
// 有效/过期条数改由 `/admin/room/summary` 提供（全站口径）：原来按当前页算，
// 一翻页数字就跳，还会把「第 2 页有 0 条过期」误读成「全站没有过期」。
const roomTotalOnline = computed(() => rooms.value.reduce((s, r) => s + (Number(r.online_count) || 0), 0))
const allRoomsSelected = computed(
  () => rooms.value.length > 0 && rooms.value.every((r) => selectedRoomIds.value.has(r.id))
)
const toggleSelectRoom = (id: number) => {
  const next = new Set(selectedRoomIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedRoomIds.value = next
}
const toggleSelectAllRooms = () => {
  const next = new Set(selectedRoomIds.value)
  if (allRoomsSelected.value) rooms.value.forEach((r) => next.delete(r.id))
  else rooms.value.forEach((r) => next.add(r.id))
  selectedRoomIds.value = next
}
const onRoomPageSize = (v: string) => {
  roomParams.value.size = Number(v)
  roomParams.value.page = 1
  void loadRooms()
}
const batchDeleteRooms = async () => {
  const ids = [...selectedRoomIds.value]
  if (ids.length === 0) return
  if (!await confirmStore.confirm({ message: t('admin.unifiedManage.roomDeleteConfirm') })) return
  try {
    await Promise.all(ids.map((id) => adminApi.deleteAdminRoom(id)))
    selectedRoomIds.value = new Set()
    await loadRooms()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.roomDeleteFailed'), 'error')
  }
}
const batchCopyRoomLinks = async () => {
  const links = [...selectedRoomIds.value]
    .map((id) => rooms.value.find((r) => r.id === id))
    .filter(Boolean)
    .map((r: any) => buildAppUrl(`/direct/room/${r.room_code}`))
    .join('\n')
  if (!links) return
  await copy(links, { successMsg: t('admin.unifiedManage.exportSuccess', { count: selectedRoomIds.value.size }) })
}

const loadRooms = async () => {
  try {
    const res = await adminApi.getAdminRoomList({
      ...roomParams.value,
      status: statusQueryParam.value,
      health: roomHealthSel.value,
    })
    if (res.detail) {
      const total = Number(res.detail.total || 0)
      const maxPage = Math.max(1, Math.ceil(total / roomParams.value.size))
      if (roomParams.value.page > maxPage) {
        roomParams.value.page = maxPage
        await loadRooms()
        return
      }
      rooms.value = (res.detail.data || []).map((r) => ({
        ...r,
        displayCreatedAt: r.created_at ? formatTimestamp(r.created_at) : '-',
        displayExpiredAt: r.is_expired
          ? t('admin.unifiedManage.expired')
          : r.expire_style === 'count'
            ? `${r.expired_count}${t('common.times')}`
            : r.expired_at
              ? formatTimestamp(r.expired_at)
              : t('send.expiration.units.forever'),
      }))
      roomParams.value.total = total
    }
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.loadFailed'), 'error')
  }
}

// ============ 审计日志 ============
const auditRows = ref<AuditLogItem[]>([])
const auditParams = ref({ page: 1, size: 20, total: 0, target_id: '', action: '', result: '' })

/** 动作 → 展示文案。后端存的是稳定的动作标识，展示层才翻译成人话。 */
const auditActionLabel = (action: string) => {
  const map: Record<string, string> = {
    upload: 'admin.unifiedManage.auditActionUpload',
    retrieve: 'admin.unifiedManage.auditActionRetrieve',
    download: 'admin.unifiedManage.auditActionDownload',
    delete: 'admin.unifiedManage.auditActionDelete',
    login: 'admin.unifiedManage.auditActionLogin',
    login_failed: 'admin.unifiedManage.auditActionLoginFailed',
    config_update: 'admin.unifiedManage.auditActionConfigUpdate',
    room_cache_upload: 'admin.unifiedManage.auditActionRoomCacheUpload',
    room_cache_delete: 'admin.unifiedManage.auditActionRoomCacheDelete',
    revoke: 'admin.unifiedManage.auditActionRevoke',
    expire_update: 'admin.unifiedManage.auditActionExpireUpdate',
    admin_update: 'admin.unifiedManage.auditActionAdminUpdate',
    file_view_preset_create: 'admin.unifiedManage.auditActionPresetCreate',
    file_view_preset_update: 'admin.unifiedManage.auditActionPresetUpdate',
    file_view_preset_delete: 'admin.unifiedManage.auditActionPresetDelete',
    collection_view_preset_create: 'admin.unifiedManage.auditActionCollectionPresetCreate',
    collection_view_preset_update: 'admin.unifiedManage.auditActionCollectionPresetUpdate',
    collection_view_preset_delete: 'admin.unifiedManage.auditActionCollectionPresetDelete',
    room_view_preset_create: 'admin.unifiedManage.auditActionRoomPresetCreate',
    room_view_preset_update: 'admin.unifiedManage.auditActionRoomPresetUpdate',
    room_view_preset_delete: 'admin.unifiedManage.auditActionRoomPresetDelete',
  }
  const key = map[action]
  return key ? t(key) : action
}

const loadAudit = async () => {
  try {
    const res = await AuditService.list({
      page: auditParams.value.page,
      size: auditParams.value.size,
      target_id: auditParams.value.target_id || undefined,
      action: auditParams.value.action || undefined,
      result: auditParams.value.result || undefined,
    })
    if (res.detail) {
      auditRows.value = res.detail.items ?? []
      auditParams.value.total = res.detail.total ?? 0
    }
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.loadFailed'), 'error')
  }
}

const onAuditPageSize = async (val: string) => {
  auditParams.value.size = Number(val)
  auditParams.value.page = 1
  await loadAudit()
}

const deleteRoom = async (room: AdminRoomItem) => {
  if (!await confirmStore.confirm({ message: t('admin.unifiedManage.roomDeleteConfirm') })) return
  try {
    await adminApi.deleteAdminRoom(room.id)
    await loadRooms()
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.roomDeleteFailed'), 'error')
  }
}

/** 复制房间链接 */
const copyRoomLink = async (room: AdminRoomItem) => {
  await copy(buildAppUrl(`/direct/room/${room.room_code}`), { successMsg: t('admin.unifiedManage.linkCopied') })
}

/** 房间详情弹窗（后台直接查看，无需跳转首页） */
const showRoomDetailModal = ref(false)
const selectedRoom = ref<AdminRoomItem | null>(null)
const showRoomDetail = (room: AdminRoomItem) => {
  selectedRoom.value = room
  showRoomDetailModal.value = true
}

// ============ 房间缓存文件（后台查看 + 强制清理） ============
const showRoomCacheModal = ref(false)
const roomCacheFiles = ref<AdminRoomCacheFile[]>([])
const roomCacheLoading = ref(false)

const openRoomCache = async (room: AdminRoomItem | null) => {
  if (!room) return
  selectedRoom.value = room
  showRoomCacheModal.value = true
  roomCacheLoading.value = true
  roomCacheFiles.value = []
  try {
    const res = await RoomService.getAdminRoomCacheFiles(room.id)
    if (res.code === 200 && Array.isArray(res.detail?.files)) {
      roomCacheFiles.value = res.detail.files
    }
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.roomCacheLoadFailed'), 'error')
  } finally {
    roomCacheLoading.value = false
  }
}

const removeRoomCacheFile = async (file: AdminRoomCacheFile) => {
  try {
    const res = await RoomService.deleteAdminRoomCacheFile(file.id)
    if (res.code === 200) {
      roomCacheFiles.value = roomCacheFiles.value.filter((f) => f.id !== file.id)
      alertStore.showAlert(t('admin.unifiedManage.roomCacheDeleted'), 'success')
      void reloadAll()
    }
  } catch {
    alertStore.showAlert(t('admin.unifiedManage.deleteFailed'), 'error')
  }
}

// ============ 通用 ============
/** 格式化过期信息：count 模式显示剩余次数；其余显示到期时间（ISO → 本地时间；forever/未设显示"永久"） */
const formatExpireAt = (expiredAt?: string | null, style?: string, count?: number): string => {
  if (style === 'count') return count !== undefined && count >= 0 ? `${count}${t('common.times')}` : t('common.times')
  if (!expiredAt) return t('send.expiration.units.forever')
  return formatTimestamp(expiredAt)
}

/**
 * 剩余时长：把「还有多久到期」说成人话。
 *
 * 与 `formatExpireAt`（显示到期**时间点**）互补：详情页要的是「还剩 3 天」这种
 * 可判断的结论，而不是让管理员自己拿到期时间跟现在相减。
 * 次数型没有时间点，直接说剩余次数；`count` 为负表示非次数模式。
 */
const remainingText = (expiredAt?: string | null, style?: string, count?: number, isExpired = false): string => {
  if (style === 'count') {
    if (typeof count === 'number' && count >= 0) {
      return count === 0 ? t('admin.unifiedManage.lifecycleNoCount') : `${count}${t('common.times')}`
    }
    return t('admin.unifiedManage.lifecycleForever')
  }
  if (!expiredAt) return t('admin.unifiedManage.lifecycleForever')
  const diff = new Date(expiredAt).getTime() - Date.now()
  const abs = Math.abs(diff)
  const days = Math.floor(abs / 86400000)
  const hours = Math.floor((abs % 86400000) / 3600000)
  const minutes = Math.floor((abs % 3600000) / 60000)
  const text =
    days > 0
      ? `${days}${t('common.day')}${hours}${t('common.hour')}`
      : hours > 0
        ? `${hours}${t('common.hour')}${minutes}${t('common.minute')}`
        : `${Math.max(1, minutes)}${t('common.minute')}`
  // 已过期时给出「已超出多久」比只显示负数更有用（判断是否还在宽限清理期内）
  return isExpired ? `${t('admin.unifiedManage.lifecycleOverdue')} ${text}` : text
}

/** 进度百分比（0~100），容量/占用的进度条用；分母为 0 视为满 */
const percentOf = (used: number, total: number): number => {
  if (!total || total <= 0) return 100
  return Math.max(0, Math.min(100, Math.round((used / total) * 100)))
}

// ============ 通用 ============
const reloadAll = () => {
  void loadFiles()
  // 增删改后汇总必须重算，否则统计条会停在旧数字上（列表已经变了、条还没变）
  void loadFileSummary()
  void loadCollections()
  void loadCollectionSummary()
  void loadRooms()
  void loadRoomSummary()
}

/** 清空搜索并刷新当前 Tab */
const clearSearch = () => {
  currentKeyword.value = ''
  void reloadCurrentTab()
}

onMounted(() => {
  loadFiles()
  loadFileSummary()
  loadPresets()
  loadCollections()
  loadCollectionSummary()
  loadRooms()
  loadRoomSummary()
})
</script>

<style scoped>
/*
 * 表头常驻：sticky 放在 th 上而不是 thead 上，兼容更多浏览器。
 * 背景必须设在 th 自身——thead 的背景会跟着表格内容滚走，
 * 只给 thead 上 sticky 时会出现「表头浮着但文字透出下面的行」。
 */
.unified-table th {
  position: sticky;
  top: 0;
  z-index: 20;
  background-color: var(--sticky-head-bg, #f9fafb);
}
</style>
