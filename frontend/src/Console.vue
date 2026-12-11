<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from "vue";
import {
  RadioTower,
  LayoutDashboard,
  Server,
  CalendarClock,
  ScanLine,
  Files,
  SlidersHorizontal,
  LogOut,
  ChevronRight,
  Menu,
} from "lucide-vue-next";
import Overview from "./views/Overview.vue";
import Servers from "./views/Servers.vue";
import Tasks from "./views/Tasks.vue";
import Capture from "./views/Capture.vue";
import Profiles from "./views/Profiles.vue";
import Settings from "./views/Settings.vue";
import { notice, problem, zone, action } from "./ui";
import { api } from "./api";
const emit = defineEmits(["logout"]);
const links = [
  ["overview", "运行概览", LayoutDashboard],
  ["servers", "Emby 服务器", Server],
  ["tasks", "自动任务", CalendarClock],
  ["capture", "请求头采集", ScanLine],
  ["profiles", "请求头配置档", Files],
  ["settings", "系统设置", SlidersHorizontal],
] as const;
const page = ref("overview"),
  mobile = ref(false),
  captureId = ref(""),
  editing = ref(false);
function sync() {
  const hash = location.hash.slice(1);
  const capture = /^profiles\/capture\/([a-f0-9]{32})$/.exec(hash);
  const key = capture ? "profiles" : hash;
  captureId.value = capture?.[1] || "";
  page.value = links.some((l) => l[0] === key) ? key : "overview";
  mobile.value = false;
  problem.value = "";
  notice.value = "";
}
function go(key: string) {
  location.hash = key;
  sync();
}
function createServer() {
  editing.value = true;
  go("servers");
}
function closeCaptureProfile() {
  history.replaceState(history.state, "", "#profiles");
  sync();
}
onMounted(() => {
  sync();
  window.addEventListener("hashchange", sync);
  action(async () => {
    zone.value = (await api("settings")).timezone;
  });
});
onUnmounted(() => window.removeEventListener("hashchange", sync));
const title = computed(() => links.find((l) => l[0] === page.value)?.[1]);
</script>
<template>
  <div class="shell">
    <aside :class="{ open: mobile }">
      <div class="wordmark">
        <span class="logo"><RadioTower :size="22" /></span>
        <div><b>KeepAlive</b><small>Emby 控制台</small></div>
      </div>
      <nav aria-label="主导航">
        <a
          v-for="[id, label, icon] in links"
          :key="id"
          :href="'#' + id"
          :aria-current="page === id ? 'page' : undefined"
          :class="{ active: page === id }"
          @click="mobile = false"
          ><component :is="icon" :size="18" />{{ label }}</a
        >
      </nav>
      <button class="exit" @click="emit('logout')">
        <LogOut :size="16" />退出登录
      </button>
    </aside>
    <div class="surface">
      <header class="top">
        <button class="mobile" aria-label="展开导航" @click="mobile = !mobile">
          <Menu :size="20" /></button
        ><span>控制台</span><ChevronRight :size="14" /><strong>{{
          title
        }}</strong
        ><span class="topzone">{{ zone }}</span>
      </header>
      <main class="content">
        <div v-if="problem" role="alert" class="alert">
          {{ problem }}<button @click="problem = ''">关闭</button>
        </div>
        <div v-if="notice" role="status" class="notice">
          {{ notice }}<button @click="notice = ''">关闭</button>
        </div>
        <Overview v-if="page === 'overview'" @create="createServer" @go="go" />
        <Servers
          v-else-if="page === 'servers'"
          :start-new="editing"
          @opened="editing = false"
        />
        <Tasks v-else-if="page === 'tasks'" /><Capture
          v-else-if="page === 'capture'"
          @profile="go('profiles/capture/' + $event)"
        />
        <Profiles
          v-else-if="page === 'profiles'"
          :key="captureId"
          :capture-id="captureId"
          @close-capture="closeCaptureProfile"
        /><Settings v-else />
      </main>
    </div>
  </div>
</template>
