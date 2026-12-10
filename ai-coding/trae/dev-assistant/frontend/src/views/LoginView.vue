<script setup lang="ts">
import AppLogo from '@/components/AppLogo.vue'
</script>

<template>
  <main class="login-page">
    <section class="login-card">
      <AppLogo />
      <div class="login-card__heading">
        <h1>欢迎回来</h1>
        <p>登录后使用研发知识与联调工作台</p>
      </div>
      <el-alert
        title="认证接口待接入（M1-01），当前暂不支持登录。"
        type="info"
        :closable="false"
        show-icon
      />
      <el-form label-position="top" class="login-form">
        <el-form-item label="账号">
          <el-input placeholder="请输入账号" disabled />
        </el-form-item>
        <el-form-item label="密码">
          <el-input type="password" placeholder="请输入密码" disabled />
        </el-form-item>
        <el-button type="primary" class="login-form__submit" disabled>
          登录（待接入）
        </el-button>
      </el-form>
    </section>
  </main>
</template>

<style scoped>
.login-page {
  display: grid;
  min-height: 100vh;
  padding: 32px 20px;
  background: #f5f7fb;
  place-items: center;
}

.login-card {
  width: min(100%, 420px);
  padding: 36px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 12px;
  box-shadow: 0 12px 36px rgb(23 35 61 / 6%);
}

.login-card__heading {
  margin: 36px 0 24px;
}

.login-card__heading h1 {
  margin: 0 0 8px;
  color: #17233d;
  font-size: 26px;
}

.login-card__heading p {
  margin: 0;
  color: #738099;
  font-size: 14px;
}

.login-form {
  margin-top: 28px;
}

.login-form__submit {
  width: 100%;
  margin-top: 8px;
}
</style>
