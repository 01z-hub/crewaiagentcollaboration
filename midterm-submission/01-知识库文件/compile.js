#!/usr/bin/env node

/**
 * compile.js — 知识库编译/校验脚本 (Knowledge Base Compilation & Validation Script)
 *
 * 功能：
 *   1. 遍历 raw/notes/, wiki/summaries/, wiki/baselines/, archive/ 中的所有 .md 文件
 *   2. 生成文件索引（文件路径、行数、预估字数）
 *   3. 校验必选目录是否存在
 *   4. 校验文件命名约定（时间戳模式、利益相关者名称模式）
 *   5. 输出汇总报告到控制台
 *   6. 将报告写入 wiki/baselines/BL-20260626-01/compile-report.json
 *   7. 报告所有命名约定违规和缺失目录
 *
 * 使用方式：
 *   node compile.js
 *
 * 依赖：纯 Node.js，无外部依赖。
 */

const fs = require('fs');
const path = require('path');

// ---------------------------------------------------------------------------
// 配置
// ---------------------------------------------------------------------------

const BASE_DIR = __dirname;

const REQUIRED_DIRS = [
  'raw/notes',
  'wiki/summaries',
  'wiki/baselines',
  'archive'
];

const SCAN_DIRS = [
  'raw/notes',
  'wiki/summaries',
  'wiki/baselines',
  'archive'
];

const REPORT_OUTPUT = path.join(BASE_DIR, 'wiki', 'baselines', 'BL-20260626-01', 'compile-report.json');

const REQUIRED_ARTIFACTS = [
  'raw/notes/课程顾问-20260624-0930-需求记录.md',
  'raw/notes/教务老师-20260624-1030-需求记录.md',
  'raw/notes/校长-20260624-1130-需求记录.md',
  'raw/notes/财务人员-20260624-1330-需求记录.md',
  'raw/notes/系统管理员-20260624-1430-需求记录.md',
  'wiki/summaries/需求分类清单.md',
  'wiki/summaries/需求问题清单.md',
  'wiki/summaries/回退记录.md',
  'wiki/summaries/用例图.puml',
  'wiki/summaries/需求验证报告.md',
  'wiki/baselines/BL-20260626-01/SRS-正式版.md',
  'wiki/baselines/BL-20260626-01/需求溯源矩阵-RTM.md',
  'wiki/baselines/BL-20260626-01/CCB审批记录.md',
  'wiki/baselines/BL-20260626-01/baseline-metadata.json'
];

const SCAN_EXTENSIONS = ['.md', '.puml', '.json', '.yaml', '.yml'];

// 原始记录层命名约定：{涉众角色}-{YYYYMMDD-HHMM}-{类型}.md
const FILENAME_PATTERN = /^([\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9]*)-(\d{8}-\d{4})-([\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9-]*)\.md$/u;

// 中文/英文混杂字数估算（连续非空白字符视为一个词）
const WORD_SPLIT_RE = /\S+/g;

// ---------------------------------------------------------------------------
// 工具函数
// ---------------------------------------------------------------------------

/**
 * 递归获取目录下所有文件的相对路径（相对于 BASE_DIR）。
 * 默认递归进入所有子目录（包括基线版本子目录）。
 */
function collectFiles(dirPath, relativeTo, extensions) {
  const results = [];
  const absDir = path.join(BASE_DIR, dirPath);

  if (!fs.existsSync(absDir)) {
    return results;
  }

  const entries = fs.readdirSync(absDir, { withFileTypes: true });
  for (const entry of entries) {
    const fullPath = path.join(absDir, entry.name);
    if (entry.isDirectory()) {
      // 递归进入子目录
      const subResults = collectFiles(path.join(dirPath, entry.name), relativeTo, extensions);
      results.push(...subResults);
    } else if (entry.isFile()) {
      const ext = path.extname(entry.name).toLowerCase();
      if (extensions.includes(ext)) {
        const relPath = path.relative(relativeTo, fullPath);
        results.push(relPath);
      }
    }
  }

  return results;
}

/**
 * 获取文件的行数与预估字数。
 */
function getFileStats(filePath) {
  const absPath = path.join(BASE_DIR, filePath);
  let lineCount = 0;
  let wordCount = 0;

  try {
    const content = fs.readFileSync(absPath, 'utf-8');
    const lines = content.split(/\r?\n/);
    lineCount = lines.length;

    // 预估字数：移除 Markdown 格式标记后统计
    const stripped = content
      .replace(/^#{1,6}\s*/gm, '')        // 标题标记
      .replace(/\*{1,3}([^*]+)\*{1,3}/g, '$1') // 粗体/斜体
      .replace(/`{1,3}[^`]*`{1,3}/g, '')  // 行内代码/代码块
      .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1') // 链接
      .replace(/!\[[^\]]*\]\([^)]*\)/g, '')    // 图片
      .replace(/^[-*+>]\s+/gm, '')         // 列表/引用
      .replace(/^\d+\.\s+/gm, '')          // 有序列表
      .replace(/\|[-:\s|]*\|/g, '')        // 表格分隔行
      .replace(/<\/?[^>]+>/g, '')          // HTML 标签
      .replace(/^---+/gm, '')              // 水平线/front matter
      .replace(/^\[.*?\]:\s*\S+/gm, '');   // 引用链接定义

    const words = stripped.match(WORD_SPLIT_RE);
    wordCount = words ? words.length : 0;
  } catch (err) {
    console.warn(`  [警告] 无法读取文件 ${filePath}: ${err.message}`);
  }

  return { lineCount, wordCount };
}

/**
 * 校验单个文件名是否满足命名约定。
 * 返回 { valid: boolean, reason?: string }
 */
function validateFileName(filePath) {
  const fileName = path.basename(filePath);
  const layer = getLayer(filePath);

  // 跳过 .gitkeep、PlantUML、JSON 等非 Markdown 正文文件。
  if (!fileName.endsWith('.md')) {
    return { valid: true, skipped: true };
  }

  // 只有 raw/notes 原始层强制时间戳命名；summary/baseline 可使用正式文档名。
  if (layer !== 1) {
    return { valid: true, skipped: true };
  }

  const match = fileName.match(FILENAME_PATTERN);
  if (!match) {
    return {
      valid: false,
      reason: `文件名 "${fileName}" 不符合原始层命名约定: {涉众角色}-{YYYYMMDD-HHMM}-{类型}.md`
    };
  }

  const [, stakeholder, timestamp, type] = match;

  // 校验时间戳合法性
  const [datePart, timePart] = timestamp.split('-');
  const year = parseInt(datePart.substring(0, 4), 10);
  const month = parseInt(datePart.substring(4, 6), 10);
  const day = parseInt(datePart.substring(6, 8), 10);
  const hour = parseInt(timePart.substring(0, 2), 10);
  const minute = parseInt(timePart.substring(2, 4), 10);

  const dateStr = `${datePart}T${timePart.substring(0, 2)}:${timePart.substring(2, 4)}:00`;
  const parsedDate = new Date(`${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}T${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}:00`);

  if (isNaN(parsedDate.getTime())) {
    return {
      valid: false,
      reason: `文件名 "${fileName}" 中的时间戳 "${timestamp}" 不合法`
    };
  }

  const dateCheck = `${parsedDate.getFullYear()}${String(parsedDate.getMonth() + 1).padStart(2, '0')}${String(parsedDate.getDate()).padStart(2, '0')}-${String(parsedDate.getHours()).padStart(2, '0')}${String(parsedDate.getMinutes()).padStart(2, '0')}`;
  if (dateCheck !== timestamp) {
    return {
      valid: false,
      reason: `文件名 "${fileName}" 中的时间戳 "${timestamp}" 不是有效的日期时间`
    };
  }

  // 校验 stakeholder 名称：中文/英文/数字组合，以中文或英文字母开头
  if (!/^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9]*$/u.test(stakeholder)) {
    return {
      valid: false,
      reason: `文件名 "${fileName}" 中的涉众标识 "${stakeholder}" 不合法（允许中文、字母与数字，以中文或字母开头）`
    };
  }

  // 校验 type：中文/英文/数字/连字符组合，以中文或英文字母开头
  if (!/^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z0-9-]*$/u.test(type)) {
    return {
      valid: false,
      reason: `文件名 "${fileName}" 中的文件类型标识 "${type}" 不合法（允许中文、字母、数字与连字符，以中文或字母开头）`
    };
  }

  return { valid: true };
}

/**
 * 判断文件所属层级。
 */
function getLayer(filePath) {
  const normalized = filePath.replace(/\\/g, '/');
  if (normalized.startsWith('raw/notes/') || normalized === 'raw/notes') {
    return 1;
  }
  if (normalized.startsWith('wiki/summaries/') || normalized === 'wiki/summaries') {
    return 2;
  }
  if (normalized.startsWith('wiki/baselines/') || normalized === 'wiki/baselines') {
    return 3;
  }
  if (normalized.startsWith('archive/') || normalized === 'archive') {
    return 4;
  }
  return 0;
}

// ---------------------------------------------------------------------------
// 主流程
// ---------------------------------------------------------------------------

function main() {
  console.log('='.repeat(70));
  console.log('  知识库编译/校验脚本 — Karpathy 四层知识库架构');
  console.log('  项目：教育培训机构教务收费管理系统');
  console.log('='.repeat(70));
  console.log('');

  const startTime = new Date();

  // ---- 步骤 1：校验必选目录 ----
  console.log('[步骤 1/5] 校验必选目录...');
  const missingDirs = [];
  for (const dir of REQUIRED_DIRS) {
    const absPath = path.join(BASE_DIR, dir);
    if (!fs.existsSync(absPath)) {
      missingDirs.push(dir);
      console.log(`  [缺失] ${dir}`);
    } else {
      console.log(`  [存在] ${dir}`);
    }
  }
  console.log('');

  // ---- 步骤 2：收集所有 .md 文件 ----
  console.log('[步骤 2/5] 收集所有 .md 文件...');
  const allFiles = [];
  for (const scanDir of SCAN_DIRS) {
    const files = collectFiles(scanDir, BASE_DIR, SCAN_EXTENSIONS);
    for (const f of files) {
      allFiles.push(f);
    }
  }
  console.log(`  共发现 ${allFiles.length} 个 .md 文件`);
  console.log('');

  // ---- 步骤 3：分析每个文件并校验命名 ----
  console.log('[步骤 3/5] 分析文件并校验命名约定...');
  const fileIndex = [];
  const namingViolations = [];
  let totalLines = 0;
  let totalWords = 0;

  for (const filePath of allFiles) {
    const stats = getFileStats(filePath);
    const layer = getLayer(filePath);
    const validation = validateFileName(filePath);

    fileIndex.push({
      filePath: filePath,
      layer: layer,
      lineCount: stats.lineCount,
      wordCount: stats.wordCount
    });

    totalLines += stats.lineCount;
    totalWords += stats.wordCount;

    // 仅对非 skip 的 .md 文件校验命名
    if (!validation.skipped && !validation.valid) {
      namingViolations.push({
        filePath: filePath,
        layer: layer,
        reason: validation.reason
      });
    }
  }

  // 按层级分组输出
  for (let layer = 1; layer <= 4; layer++) {
    const layerFiles = fileIndex.filter(f => f.layer === layer);
    if (layerFiles.length > 0) {
      const layerNames = ['', 'Layer 1 (raw/notes)', 'Layer 2 (wiki/summaries)', 'Layer 3 (wiki/baselines)', 'Layer 4 (archive)'];
      console.log(`  ${layerNames[layer]} — ${layerFiles.length} 个文件`);
      for (const f of layerFiles) {
        console.log(`    ${f.filePath}  (行: ${f.lineCount}, 预估字: ${f.wordCount})`);
      }
    }
  }

  if (namingViolations.length > 0) {
    console.log('');
    console.log(`  *** 命名约定违规: ${namingViolations.length} 个 ***`);
    for (const v of namingViolations) {
      console.log(`    - ${v.filePath}`);
      console.log(`      ${v.reason}`);
    }
  } else {
    console.log('');
    console.log('  所有 .md 文件命名约定校验通过。');
  }
  console.log('');

  // ---- 步骤 4：统计汇总 ----
  console.log('[步骤 4/5] 统计汇总与必备产物检查...');
  const layerStats = {};
  for (let layer = 1; layer <= 4; layer++) {
    const layerFiles = fileIndex.filter(f => f.layer === layer);
    layerStats[`layer${layer}`] = {
      fileCount: layerFiles.length,
      totalLines: layerFiles.reduce((sum, f) => sum + f.lineCount, 0),
      totalWords: layerFiles.reduce((sum, f) => sum + f.wordCount, 0)
    };
  }

  console.log(`  总文件数: ${allFiles.length}`);
  console.log(`  总行数:   ${totalLines}`);
  console.log(`  预估总字数: ${totalWords}`);
  console.log('');
  for (let layer = 1; layer <= 4; layer++) {
    const s = layerStats[`layer${layer}`];
    const layerNames = ['', 'Layer 1 (raw/notes)', 'Layer 2 (wiki/summaries)', 'Layer 3 (wiki/baselines)', 'Layer 4 (archive)'];
    console.log(`  ${layerNames[layer]}: ${s.fileCount} 文件, ${s.totalLines} 行, ${s.totalWords} 字`);
  }

  const missingArtifacts = [];
  for (const artifact of REQUIRED_ARTIFACTS) {
    const absPath = path.join(BASE_DIR, artifact);
    if (!fs.existsSync(absPath)) {
      missingArtifacts.push(artifact);
    }
  }

  if (missingArtifacts.length > 0) {
    console.log('');
    console.log(`  *** 必备产物缺失: ${missingArtifacts.length} 个 ***`);
    for (const artifact of missingArtifacts) {
      console.log(`    - ${artifact}`);
    }
  } else {
    console.log('');
    console.log('  必备产物检查通过。');
  }
  console.log('');

  // ---- 步骤 5：生成 JSON 报告 ----
  console.log('[步骤 5/5] 生成编译报告...');

  // 确保输出目录存在
  const outputDir = path.dirname(REPORT_OUTPUT);
  if (!fs.existsSync(outputDir)) {
    fs.mkdirSync(outputDir, { recursive: true });
  }

  const endTime = new Date();
  const report = {
    meta: {
      project: '教育培训机构教务收费管理系统',
      architecture: 'Karpathy Four-Layer Knowledge Base',
      generatedAt: startTime.toISOString(),
      executionTimeMs: endTime - startTime
    },
    directoryCheck: {
      required: REQUIRED_DIRS,
      missing: missingDirs,
      allPresent: missingDirs.length === 0
    },
    artifactCheck: {
      required: REQUIRED_ARTIFACTS,
      missing: missingArtifacts,
      allPresent: missingArtifacts.length === 0
    },
    namingConvention: {
      pattern: 'raw/notes/{涉众角色}-{YYYYMMDD-HHMM}-{类型}.md',
      regex: FILENAME_PATTERN.source,
      totalChecked: allFiles.length,
      violations: namingViolations.length,
      violationDetails: namingViolations
    },
    summary: {
      totalFiles: allFiles.length,
      totalLines: totalLines,
      totalWords: totalWords,
      byLayer: layerStats
    },
    fileIndex: fileIndex
  };

  fs.writeFileSync(REPORT_OUTPUT, JSON.stringify(report, null, 2), 'utf-8');
  console.log(`  报告已写入: ${REPORT_OUTPUT}`);
  console.log('');

  // ---- 最终结论 ----
  console.log('='.repeat(70));
  let hasIssues = false;
  if (missingDirs.length > 0) {
    console.log(`  警告: ${missingDirs.length} 个必选目录缺失`);
    hasIssues = true;
  }
  if (namingViolations.length > 0) {
    console.log(`  警告: ${namingViolations.length} 个文件命名约定违规`);
    hasIssues = true;
  }
  if (missingArtifacts.length > 0) {
    console.log(`  警告: ${missingArtifacts.length} 个必备产物缺失`);
    hasIssues = true;
  }
  if (!hasIssues) {
    console.log('  知识库校验全部通过！');
  }
  console.log('='.repeat(70));
}

main();
