/**
 * 构建「独立产物目录」dist/：后端（server/）+ 编译后的前端（frontend/dist → dist/web）。
 *
 * 设计意图 —— 源码与产物彻底分离：
 *   调试期：server/ 与 frontend/ 各自独立运行（前后端分离，互不依赖）。
 *   发布期：本脚本把两者组装进一个自包含的 dist/，它不依赖任何源码目录，
 *          可直接 `cd dist && python main.py` 运行，或作为 Docker/部署的交付单元。
 *
 * 为什么后端代码要「复制」而不是「引用」：
 *   后端 core/settings.py 用 BASE_DIR = 自身上两级 定位数据目录、.env、VERSION；
 *   core/version.py 用 parents[1] 定位 VERSION。把后端复制进 dist/ 根后，
 *   BASE_DIR 自然指向 dist/，VERSION 也在 dist/ 根，路径逻辑零改动。
 *   前端产物放 dist/web/，后端通过 BASE_DIR / "web" 读取，源码布局下该目录不存在
 *   （调试期走主题模板回退），产物布局下由本脚本注入。
 *
 * 同步策略（不依赖整目录删除 —— Windows 目录句柄常被占用）：
 *   1) 覆盖式复制 server/* → dist/*，frontend/dist → dist/web
 *   2) 逐文件删除 dist 中源里已不存在的产物（旧 hash chunk / 旧入口）
 */
import { cpSync, existsSync, mkdirSync, readdirSync, rmSync, rmdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const rootDir = fileURLToPath(new URL('..', import.meta.url))
const serverDir = join(rootDir, 'server')
const webSrc = join(rootDir, 'frontend', 'dist')
const distDir = join(rootDir, 'dist')
const webDest = join(distDir, 'web')

// 后端复制时排除的条目：测试、缓存、本地环境文件不进交付产物。
// data 也必须排除：那是本地开发库与上传件（含管理员口令哈希），交付物里只应留空目录，
// 由应用首次启动时自建；否则 `cp -r server dist` 会把开发数据当成发布数据发出去。
const SERVER_EXCLUDES = new Set([
  'tests', '__pycache__', '.pytest_cache', '.pytest_tmp', '.venv', 'pytest.ini', 'data',
])

// 本地 .env 一律排除（含 .env.local 等变体），但保留 .env.example / .env.mysql.example 模板，
// 便于拿到产物目录的人据此配置。注意不能用 Set 精确匹配 '.env.*' —— 那只是字面量文件名。
function isLocalEnv(name) {
  return name.startsWith('.env') && !name.endsWith('.example')
}
function isExcluded(name) {
  return SERVER_EXCLUDES.has(name) || isLocalEnv(name)
}

function listFiles(dir, base = dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) listFiles(p, base, out)
    else out.push(relative(base, p))
  }
  return out
}

// 自底向上移除空目录（清理后残留的 __pycache__ 等）。非空的跳过，占用失败也不影响运行。
function pruneEmptyDirs(dir, protectedNames = new Set()) {
  for (const name of readdirSync(dir)) {
    if (protectedNames.has(name)) continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) pruneEmptyDirs(p, protectedNames)
  }
  try { rmdirSync(dir) } catch { /* 非空或被占用：保留即可 */ }
}

/**
 * @param filter    (name) => boolean，参与复制/清理的条目判定（递归生效，排除子目录缓存）
 * @param protect   Set<string>，目标中受保护的条目名，清理阶段永不删除
 *                  （后端同步时传 {'web'}：那是前端产物，由另一次 syncDir 负责）
 */
function syncDir(src, dest, filter = () => true, protect = new Set()) {
  mkdirSync(dest, { recursive: true })
  for (const name of readdirSync(src)) {
    if (!filter(name)) continue
    const s = join(src, name)
    const d = join(dest, name)
    if (statSync(s).isDirectory()) {
      syncDir(s, d, filter, new Set())
    } else {
      cpSync(s, d, { force: true })
    }
  }
  // 清理目标中源已不存在的文件（旧 hash chunk / 换名入口），跳过受保护条目。
  const srcFiles = new Set()
  for (const name of readdirSync(src)) {
    if (!filter(name)) continue
    const s = join(src, name)
    if (statSync(s).isDirectory()) {
      for (const f of listFiles(s, s)) srcFiles.add(join(name, f))
    } else {
      srcFiles.add(name)
    }
  }
  let removed = 0
  for (const name of readdirSync(dest)) {
    if (protect.has(name)) continue
    const d = join(dest, name)
    // 源端被过滤掉的条目（__pycache__ / 本地 .env 等），目标里也不该残留。
    // 逐文件删除而非整目录 rm -rf：Windows 目录句柄常被占用，整目录删除会失败。
    if (!filter(name)) {
      if (statSync(d).isDirectory()) {
        for (const f of listFiles(d, d)) {
          try { rmSync(join(d, f), { force: true }); removed += 1 } catch { /* 占用则跳过 */ }
        }
      } else {
        try { rmSync(d, { force: true }); removed += 1 } catch { /* 占用则跳过 */ }
      }
      continue
    }
    if (statSync(d).isDirectory()) {
      for (const f of listFiles(d, d)) {
        const rel = join(name, f)
        if (!srcFiles.has(rel)) {
          try { rmSync(join(dest, rel), { force: true }); removed += 1 } catch { /* 占用则跳过 */ }
        }
      }
    } else if (!srcFiles.has(name)) {
      try { rmSync(d, { force: true }); removed += 1 } catch { /* 占用则跳过 */ }
    }
  }
  return removed
}

// 前置校验：前端必须先构建
if (!existsSync(join(webSrc, 'index.html'))) {
  console.error('[build-release] frontend/dist/index.html 不存在，请先运行 pnpm build')
  process.exit(1)
}
if (!existsSync(join(serverDir, 'main.py'))) {
  console.error('[build-release] server/main.py 不存在，后端源码缺失')
  process.exit(1)
}

mkdirSync(distDir, { recursive: true })
// 后端同步：过滤函数递归排除缓存/本地 .env/data；清理时保护 web/（前端产物由下一次同步负责）
// 与 data/（可能是有人正在 dist/ 里跑着服务的活数据 —— 只跳过复制，绝不能顺手删掉）。
const backendFilter = (name) => !isExcluded(name)
const backendProtect = new Set(['web', 'data'])
const removedBackend = syncDir(serverDir, distDir, backendFilter, backendProtect)
// 清除被过滤后残留的空目录（如 __pycache__）：非空目录 rmdir 会抛错并被吞掉，安全。
pruneEmptyDirs(distDir, backendProtect)
const removedWeb = syncDir(webSrc, webDest)

// 交付自检
for (const f of ['main.py', 'VERSION', 'requirements.txt', join('web', 'index.html')]) {
  if (!existsSync(join(distDir, f))) {
    console.error(`[build-release] 产物缺少关键文件：dist/${f}`)
    process.exit(1)
  }
}
const assets = readdirSync(join(webDest, 'assets')).filter((f) => statSync(join(webDest, 'assets', f)).isFile())
console.log(`[build-release] 已生成独立产物 dist/：后端 + web/（${assets.length} 个 assets，清理 ${removedBackend + removedWeb} 个旧文件）`)
console.log('[build-release] 运行：cd dist && python main.py')
