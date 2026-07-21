# 测试视频 Fixtures

M0/M1 阶段的基准测试视频。用于端到端流程验证、时长预估校准、对齐质量评估。

## 基准测试视频

| # | URL | 用途 | 备注 |
|---|-----|------|------|
| 1 | https://www.youtube.com/watch?v=8nD5DeNGNHU | M0 端到端打通 | 首选，先跑通 |
| 2 | https://www.youtube.com/watch?v=B7zIMW-5Uvk | M1 对齐质量评估 | |
| 3 | https://www.youtube.com/watch?v=GrNbuWWJYiI | M1 时长预估校准 | |

## 使用方式

- M0 阶段：用视频 1 跑通全 pipeline，不追求质量
- M1 阶段：三个视频全部跑，用于校准字/秒速率、评估对齐质量
- 黄金样本回归：三个视频固定作为回归基准，每次重要改动重跑

## 注意

- 测试视频版权归原作者所有，仅用于内部开发测试
- 不将翻译后的视频分发或上传至任何公开平台
- 用户需自行提供 YouTube URL，我们不缓存视频内容
