<script setup lang="ts">
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { login } from '@/api/auth'
import AppLogo from '@/components/AppLogo.vue'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()

const formRef = ref<FormInstance>()
const form = reactive({
  username: '',
  password: '',
})
const rules: FormRules = {
  username: [{ required: true, message: '请输入账号', trigger: 'blur' }],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 8, message: '密码至少 8 位', trigger: 'blur' },
  ],
}
const submitting = ref(false)
const errorMessage = ref('')

async function handleSubmit() {
  if (!formRef.value) {
    return
  }
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) {
    return
  }

  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await login(form.username.trim(), form.password)
    authStore.setToken(result.access_token)
    ElMessage.success(`欢迎回来，${result.user.username}`)
    const redirect =
      typeof route.query.redirect === 'string' ? route.query.redirect : '/chat'
    await router.replace(redirect)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登录失败'
  } finally {
    submitting.value = false
  }
}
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
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        :closable="false"
        show-icon
        class="login-card__alert"
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        class="login-form"
        @submit.prevent="handleSubmit"
      >
        <el-form-item label="账号" prop="username">
          <el-input v-model="form.username" placeholder="请输入账号" autocomplete="username" />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            placeholder="请输入密码"
            show-password
            autocomplete="current-password"
            @keyup.enter="handleSubmit"
          />
        </el-form-item>
        <el-button
          type="primary"
          native-type="submit"
          class="login-form__submit"
          :loading="submitting"
        >
          登录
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

.login-card__alert {
  margin-bottom: 16px;
}

.login-form {
  margin-top: 8px;
}

.login-form__submit {
  width: 100%;
  margin-top: 8px;
}
</style>
