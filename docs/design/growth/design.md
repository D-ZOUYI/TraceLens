---
version: anydesign-1
name: TraceLens 增长分析看板
source: https://www.bilibili.com/opus/1287474587968208905
captured_at: 2027-01-01
description: |
  参考第十节的后台截图，将指标卡、趋势、漏斗和明细按阅读次序安排。
  TraceLens 使用竖向导航、森林绿指标卡和分渠道配色，形成自己的界面。
colors:
  surface: "#F3F6F4"
  panel: "#FFFFFF"
  ink: "#152C27"
  muted: "#526960"
  line: "#DFE8E2"
  accent: "#126C53"
  feature: "#16463A"
  selected: "#E2F2E9"
  search: "#397CA8"
  ai: "#229270"
typography:
  heading: { fontFamily: "system-ui, Microsoft YaHei, sans-serif", fontSize: 32px, fontWeight: 700, lineHeight: 1.25 }
  kpi: { fontFamily: "system-ui, Microsoft YaHei, sans-serif", fontSize: 30px, fontWeight: 740, letterSpacing: -0.045em }
  detail: { fontFamily: "system-ui, Microsoft YaHei, sans-serif", fontSize: 13px, fontWeight: 400 }
spacing:
  scale: [8, 12, 16, 18, 32]
rounded:
  control: 9px
  panel: 15px
shadows:
  card: "0 1px 2px #183B2810"
components:
  kpi-card: { backgroundColor: "{colors.panel}", textColor: "{colors.ink}", rounded: "{rounded.panel}", padding: 16px }
  data-panel: { backgroundColor: "{colors.panel}", textColor: "{colors.ink}", rounded: "{rounded.panel}", padding: 18px }
  segmented-control: { rounded: "{rounded.control}", textColor: "{colors.muted}" }
---

# Design Analysis: TraceLens 增长分析看板

> 使用 `anydesign` 拆解桌面参考图并记录 TraceLens 的界面实现。采集于 2027-01-01。

## Source

通过浏览器查看第十节的数据总览、国内外对比、来源与引用、SEO 看板四张桌面截图。图片上的红色框线是文章讲解标注。下文设计令牌为 TraceLens 采用的值。 [参考文章](https://www.bilibili.com/opus/1287474587968208905)

## TL;DR

参考图把关键指标做成一排，把趋势和漏斗放在同一视野，并用颜色区分渠道和进度。TraceLens 沿用这套阅读顺序，使用竖向菜单和一张深绿主卡，将地区、渠道筛选和首次归因集中在增长页。

## 1. Visual identity

确认可从截图直接观察到的做法标为 ✅，对其目的的推断标为 ⚠️。

- ✅ 尺寸最大的文字留给指标值。标题、指标名、比较期和表格形成明确的层级。
- ✅ 总览趋势使用两条有色线，漏斗横条和渠道类别有连续的色彩编码。体检与模型覆盖状态在文字附近用色提示。
- ⚠️ 白色卡片、浅灰背景和细分隔线让密集数字仍可横向比较。TraceLens 用 `{colors.feature}` (#16463A) 作为每页首要指标的背景，让第一眼落点明确。

## 2. Design System (tokens)

### 2.1 Colors

| Token | Hex | 作用 | 用途 | 置信度 |
| --- | --- | --- | --- | --- |
| `surface` | #F3F6F4 | 页面底色 | 桌面和移动端 | ✅ |
| `panel` | #FFFFFF | 内容底色 | 指标、图表、表格 | ✅ |
| `ink` | #152C27 | 主文字 | 标题、指标值、表格内容 | ✅ |
| `muted` | #526960 | 辅助文字 | 日期、单位、表头 | ✅ |
| `line` | #DFE8E2 | 边界 | 卡片和输入框 | ✅ |
| `accent` | #126C53 | 操作色 | 链接、焦点、进度 | ✅ |
| `feature` | #16463A | 主指标背景 | 指标区首卡 | ✅ |
| `selected` | #E2F2E9 | 选中底色 | 导航、渠道筛选 | ✅ |
| `search` | #397CA8 | 搜索渠道 | SEO 条形及漏斗首步 | ✅ |
| `ai` | #229270 | AI 渠道 | GEO 条形 | ✅ |

### 2.2 Typography

系统无衬线搭配中文本地字体。数字开启等宽排版。参考截图的确切字体 ⚠️ 无法从像素判断。

| Token | 大小 | 字重 | 用途 |
| --- | --- | --- | --- |
| `heading` | 24–32px | 700 | 页面标题 |
| `kpi` | 21–30px | 740 | 指标数字 |
| `detail` | 13px | 400 | 表格、日期及口径 |

### 2.3 Spacing

指标间隔 12px，两列面板间隔 16px，桌面面板内距 18px。

### 2.4 Radii

 `{rounded.panel}` (15px) 用于面板，`{rounded.control}` (9px) 用于分段控件外框。

### 2.5 Elevation system

 `{shadows.card}` 用于内容面板和选中按钮。日期弹层提升阴影以便识别遮挡边界。

### 2.6 Borders

边界使用 1px `{colors.line}` (#DFE8E2)。键盘焦点使用 2px `{colors.accent}` (#126C53) 描边。

### 2.7 Accessibility quick-check

AnyDesign 检查了五组界面文本。卡片辅助文字对比度 5.92:1，白字对深绿主卡 10.65:1，五组均达到常规文本 AA。 [对比度报告](design-a11y.md)

## 3. Components Inventory

### 3.1 Generic components

#### kpi-card

常规卡片为白色，首张承载最重要的量。指标名在上，数字居中，变化率或数据日期在下。第一张卡片的深色状态在桌面与手机一致。

#### data-panel

标题靠左。跳转到详表的按钮靠右。表格超宽时在面板内滚动。

#### segmented-control

短周期、趋势序列和地区维度均有分段切换。使用 `aria-pressed` 和填充底色标明当前项。

### 3.2 Signature components

- 趋势使用双色折线，分别以实线和虚线区分。移动指针、点按或用方向键可选择日期，图顶显示当日数字。漏斗按首步缩放宽度，同时显示每步较上一步的通过率和流失数。
- 流量分布使用环图展示会话占比。选择图例后，环图突出该渠道，平台排行按相同渠道筛选。各渠道同时使用文字和颜色标识。
- TraceLens 标志用开口镜头环与上扬的访问轨迹组成，以森林绿为底、薄荷绿为前景。侧栏和浏览器标签页共用这枚标志。 [Logo 文件](../../../dashboard/tracelens-mark.png)

## 4. Layout & Composition

### 4.1 Grid & containers

宽屏左侧导航为 204px，主内容带弹性留白。总览的趋势宽于漏斗，流量页配对地区、渠道和日志，SEO 页先显示进度再显示明细。

### 4.2 Composition patterns

关键数字 → 对比图 → 明细。SEO 的独立快照日期放在对应指标卡下方。

### 4.3 Responsive behavior

✅ TraceLens 在 800px 以下切换为横向可滑动菜单，在 605px 以下把内容面板堆成一列。当前参考图为桌面截图，手机设计取自本项目的实现。

### 4.4 Image behavior

图形来自数据，按容器缩放。用于报告的线、面积和条形均配套数值或文字。

## 5. Reconstruction Notes

原生 HTML、CSS 和 JavaScript 读取 TraceLens JSON API。优先检查空数据、部分 SEO 数据和移动端长表格。SEO 缺少输入时标出待导入，真实零值按零显示。

## 6. Do's and Don'ts

### Do

- 用 `{colors.feature}` (#16463A) 聚焦每页首卡。
- 用 `{colors.selected}` (#E2F2E9) 显示选中状态，并保留选项文字。
- 用 `{colors.search}` (#397CA8) 和 `{colors.ai}` (#229270) 辅助区分搜索和 AI 渠道。

### Don't

- 页面若同时使用多张 `{colors.feature}` (#16463A) 卡片，首要指标会失去优先级。
- 仅用 `{colors.search}` (#397CA8) 和 `{colors.ai}` (#229270) 区分渠道会丢失文字提示。
- 给每个明细单元格都加 `{colors.line}` (#DFE8E2) 外框会割裂阅读行。

## 7. Open Questions

- ❓ 参考图未提供手机状态、菜单焦点状态及字体源文件。TraceLens 以本项目的响应式与键盘状态为准。
- ❓ 参考图只展示了示例数值。实际站点的数据频率取决于日志和快照输入。

## 8. Companion files

- [design-tokens.json](design-tokens.json) 由 AnyDesign 生成。
- [design-a11y.md](design-a11y.md) 由 AnyDesign 对比度脚本生成。
- [dashboard/styles.css](../../../dashboard/styles.css) 为落地样式。
