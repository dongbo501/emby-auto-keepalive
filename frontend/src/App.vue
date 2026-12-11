<script setup lang="ts">
import { ref, onMounted } from "vue";
import { RadioTower, Activity, LogOut } from "lucide-vue-next";
import { api } from "./api";
import Console from "./Console.vue";
const session = ref<any>(null),
  username = ref("admin"),
  password = ref(""),
  error = ref(""),
  busy = ref(false);
onMounted(async () => {
  try {
    session.value = await api("session");
  } catch (e) {
    error.value = String(e);
  }
});
async function submit() {
  busy.value = true;
  try {
    await api(session.value.initialized ? "login" : "setup", "POST", {
      username: username.value,
      password: password.value,
    });
    password.value = "";
    session.value = await api("session");
    error.value = "";
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}
async function logout() {
  await api("logout", "POST");
  session.value = await api("session");
}
</script>
<template>
  <main v-if="!session?.authenticated" class="gate">
    <section class="identity">
      <span class="brand"><RadioTower /> KeepAlive</span>
      <div>
        <p class="eyebrow">EMBY AUTO KEEPALIVE</p>
        <h1>媒体服务器<br />管理控制台</h1>
        <p>管理服务器周期、播放任务和客户端请求。</p>
      </div>
      <div class="signal" aria-hidden="true">
        <i
          v-for="i in 32"
          :key="i"
          :style="{
            height:
              15 + Math.abs(Math.sin(i * 0.7) * Math.cos(i * 0.17)) * 80 + '%',
          }"
        />
      </div>
    </section>
    <section class="login">
      <form v-if="session" @submit.prevent="submit">
        <Activity class="mark" />
        <h2>{{ session.initialized ? "登录控制台" : "创建管理员" }}</h2>
        <p>
          {{
            session.initialized
              ? "使用管理员账号访问控制台。"
              : "首次使用，请设置管理账号与密码。"
          }}
        </p>
        <label
          >管理员账号<input
            v-model="username"
            autocomplete="username"
            required
            maxlength="80" /></label
        ><label
          >密码<input
            v-model="password"
            type="password"
            :autocomplete="
              session.initialized ? 'current-password' : 'new-password'
            "
            :minlength="session.initialized ? 1 : 12"
            required /></label
        ><small v-if="!session.initialized">至少 12 个字符</small
        ><button class="primary" :disabled="busy">
          {{ session.initialized ? "登录" : "创建并进入" }}
        </button>
      </form>
      <p role="alert">{{ error }}</p>
    </section>
  </main>
  <Console v-else @logout="logout" />
</template>
