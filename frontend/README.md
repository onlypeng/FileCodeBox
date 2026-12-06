# @filecodebox/frontend

FileCodeBox 的**前端 workspace 包**（Vue 3 + Vite + TypeScript），与 Python 后端同仓，
位于仓库根 `frontend/` 目录。仓库根是 pnpm workspace，统一管理工作区依赖与脚本。

> 调试期前后端分离：后端在 `server/` 独立运行（纯 API），本包 `pnpm dev` 起独立 dev server。
> 正式运行用根脚本 `pnpm build:release`：先 `pnpm build` 产出 `frontend/dist`，
> 再由 `scripts/build-release.mjs` 把后端与本包产物组装成独立目录 `dist/`（前端落在 `dist/web/`）。
> Docker 镜像同为 multi-stage：Node 阶段编译前端、Python 阶段组装后端 + web/，不依赖入库产物。

---

## 技术栈

| 层 | 选型 |
|----|------|
| 框架 | Vue 3（`<script setup>` + Composition API）、Vite 7 |
| 类型 | TypeScript、`vue-tsc` |
| 状态 | Pinia |
| 国际化 | vue-i18n（简体中文 / 繁体中文 / English） |
| 样式 | Tailwind CSS |
| 图标 | lucide-vue-next |
| HTTP | axios（统一封装在 `src/services/client.ts`） |
| 实时 | WebSocket、WebRTC（P2P + TURN） |

分层边界与导入规则见 [ARCHITECTURE.md](./ARCHITECTURE.md)（**改动前请先读**）。

---

## 本地开发

环境要求：Node.js 20+。包管理器统一为 pnpm（由 corepack 管理，版本锁定在根 `package.json`
的 `packageManager` 字段），所有命令在**仓库根**执行。

```bash
corepack enable     # 首次执行
pnpm install
pnpm dev
```

开发服务器默认 `http://localhost:5173`，绑定 `0.0.0.0` 以便局域网设备访问。
`vite.config.ts` 里配置了代理，把以下前缀转发到后端 `http://localhost:12345`：

`/admin`、`/share`、`/chunk`、`/presign`、`/collection`、`/delivery`、`/room`、`/ws`，
以及 `POST /`（公共配置接口）。

因此**必须先启动后端**，否则页面拿不到配置。

```bash
# 另一个终端，在 server/ 下启动（迁移执行依赖该目录为 CWD）
# 虚拟环境创建与依赖安装见仓库根 readme.md
cd server
.venv/Scripts/python.exe main.py        # Windows
# python main.py                        # Linux/macOS（已激活 .venv）
```

---

## 常用命令

以下命令均在**仓库根**执行（pnpm workspace 脚本）：

| 命令 | 作用 |
|------|------|
| `pnpm dev` | 启动开发服务器（5173） |
| `pnpm typecheck` | `vue-tsc --build --force`，只做类型检查 |
| `pnpm --filter @filecodebox/frontend check:architecture` | 校验分层边界与导入规则 |
| `pnpm build` | `clean` → `check:architecture` → `check:i18n` → `typecheck` → `build:only` |
| `pnpm build:release` | `pnpm build` + 组装独立产物 `dist/`（后端 + web/） |
| `pnpm preview` | 本地预览构建产物 |
| `pnpm lint` | ESLint 自动修复 |
| `pnpm format` | Prettier 格式化 `src/` |

> **`typecheck 通过 ≠ 能构建。**`vue-tsc` 与 `@vue/compiler-sfc` 检查的规则集不同：
> 在 `<script setup>` 里写 `export interface` / `export const` 时类型检查完全不报错，
> 但 `vite build` 会直接失败。凡是要被别的文件 import 的常量/类型/接口，
> 一律放到独立的 `.ts` 文件，组件内只留 `import`。

---

## 构建与同步（必读）

所有命令在**仓库根**执行，使用 pnpm 统一脚本：

```bash
corepack enable                 # 首次：按根 package.json 激活 pnpm
pnpm install                    # 安装整个 workspace 的依赖
pnpm dev                        # 启动前端 dev server（5173）
pnpm build                      # 只构建前端 → frontend/dist
pnpm build:release              # 构建 + 组装独立产物 → dist/（后端 + web/）
pnpm typecheck / lint / format  # 统一校验与格式化
```

`pnpm build` 的前置步骤 `scripts/clean-dist.mjs` 会先清理 `dist`：项目配置了
`emptyOutDir: false`，不清理的话带 hash 的旧 chunk 会不断累积。
清理失败时脚本会 **rename 隔离**而不是中断构建（这个环境里批量删除大目录常被拦截）。

`pnpm build:release` 在构建后调用根 `scripts/build-release.mjs`，把 `server/` 复制到
`dist/` 根、把 `frontend/dist` 复制为 `dist/web/`。后端通过 `BASE_DIR / "web"` 读取页面，
源码布局（`server/`）下该目录不存在、走主题模板回退，产物布局（`dist/` 或镜像 `/app`）下
由脚本注入。`dist/` 不入库——源码仓只维护 `server/` 与 `frontend/` 两份源码。

---

## 目录速览

```
src/
├── views/          页面编排（布局、组件组合、事件绑定）
├── components/     可复用 UI 组件（只收 props、发 emits）
├── composables/    业务流程与页面状态
├── services/       API 访问层（统一 HTTP 客户端 + 上传策略）
├── stores/         Pinia 跨页面共享状态
├── types/          领域类型定义
├── utils/          纯工具、存储 helper、URL 构造、文件处理
├── i18n/           三语言文案
├── workers/        Web Worker（下载后 SHA-256 校验）
├── router/         路由与鉴权守卫
└── constants/      常量（请注明约束与取值理由）
```

---

## 新增前端配置项

后台配置项需要**同时**改 `ConfigState` 和 `PublicConfig` 两个类型
（见 `src/types/config.ts`），只改一个会让 `vue-tsc` 报 TS2353。
后端还要同步 `UpdateConfigRequest` 白名单，否则后台改了值不生效。

---

## 代码注解规范

统一规范见后端仓库的 [docs/contributing.md](https://github.com/onlypeng/FileCodeBox/blob/master/docs/contributing.md)。
核心一条：**注解写「为什么」，不写「做了什么」**。每个文件顶部要有模块说明，
说明它解决什么问题、关键设计取舍、刻意不做什么。

---

## 许可证

LGPL-3.0（与后端仓库一致）。
