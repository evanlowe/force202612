# PR/MR Review

## 变更概述

- URL：{{canonical_review_url}}
- Base SHA：`{{base_sha}}`
- Head SHA：`{{head_sha}}`
- 实际覆盖范围：{{coverage}}

{{change_overview}}

## 问题与建议

{{findings}}

确认问题必须附本轮 SHA 的文件位置或 diff 片段、触发条件、实际行为、影响和修复方向。一般改进建议不得写成已确认缺陷。

## 测试缺口与待验证项

{{validation_and_limitations}}

只评价实际读到的测试，说明哪些分支有覆盖、哪些缺失和测试是否执行。未知依赖行为与访问失败单独说明，不能据此断言代码有 Bug。

## 合并建议

{{merge_recommendation}}

说明依据与重要限制；已合并时给出后续建议。需要额外验证时，先完成静态结论，再提出具体方案并询问用户。
