<template>
  <div class="app-shell">
    <aside class="app-side">
      <h1 class="app-title">舆情早报台</h1>
      <nav class="nav-list">
        <RouterLink v-for="item in navItems" :key="item.path" :to="item.path" class="nav-item">
          {{ item.label }}
        </RouterLink>
      </nav>
    </aside>
    <main class="app-main">
      <header class="app-head">
        <span class="head-desc">本地文本分类模型根据采集的舆情消息判断情感倾向和风险等级，展示判断依据，并将低置信度预测交给人工研判。</span>
      </header>
      <RouterView :key="$route.path" />
    </main>
  </div>
</template>

<script setup lang="ts">
const navItems = [{ label: "运营概览", path: "/" }, { label: "舆情采集", path: "/message" }, { label: "标签体系", path: "/label" }, { label: "训练样本", path: "/sample" }, { label: "语料版本", path: "/corpus" }, { label: "模型管理", path: "/model" }, { label: "告警阈值", path: "/threshold" }, { label: "预测结果", path: "/predict" }, { label: "判断依据", path: "/evidence" }, { label: "人工研判", path: "/review" }, { label: "采集渠道", path: "/source" }, { label: "验证案例", path: "/verify" }, { label: "混淆矩阵", path: "/confusion" }, { label: "覆盖评估", path: "/eval_coverage" }, { label: "采集批次", path: "/batch" }, { label: "模型发布", path: "/release" }, { label: "舆情日报", path: "/report" }, { label: "纠错记录", path: "/correct" }, { label: "研判交接", path: "/handover" }, { label: "黑名单词", path: "/blacklist" }, { label: "白名单源", path: "/whitelist" }]
</script>
