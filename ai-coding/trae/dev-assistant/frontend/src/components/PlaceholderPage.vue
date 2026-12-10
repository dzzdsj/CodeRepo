<script setup lang="ts">
defineProps<{
  title: string
  description: string
}>()
</script>

<template>
  <section class="placeholder-page">
    <div class="placeholder-page__heading">
      <span>功能模块</span>
      <h2>{{ title }}</h2>
      <p>{{ description }}</p>
    </div>
    <el-card shadow="never" class="placeholder-page__card">
      <el-empty description="当前模块为工程骨架占位页，功能将在后续里程碑中提供。" :image-size="96" />
    </el-card>
  </section>
</template>

<style scoped>
.placeholder-page {
  max-width: 1120px;
  margin: 0 auto;
}

.placeholder-page__heading {
  margin-bottom: 24px;
}

.placeholder-page__heading span {
  color: #315efb;
  font-size: 12px;
  font-weight: 600;
}

.placeholder-page__heading h2 {
  margin: 8px 0;
  color: #17233d;
  font-size: 26px;
}

.placeholder-page__heading p {
  margin: 0;
  color: #738099;
  font-size: 14px;
}

.placeholder-page__card {
  min-height: 360px;
  border-color: #e8ecf3;
  border-radius: 10px;
}

.placeholder-page__card :deep(.el-card__body) {
  display: grid;
  min-height: 358px;
  place-items: center;
}
</style>
