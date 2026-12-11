<script setup lang="ts">
import { ref, computed } from "vue";
import {
  Plus,
  Server,
  Clock3,
  CircleCheck,
  TriangleAlert,
  ArrowUpRight,
  CalendarDays,
  Activity,
  Database,
  Radio,
  Layers,
} from "lucide-vue-next";
import { api } from "../api";
import { date, polling, size, zone } from "../ui";
const emit = defineEmits(["create", "go"]);
const stats = ref<any>(null),
  servers = ref<any[]>([]),
  tasks = ref<any[]>([]);
polling(async () => {
  const [s, list, t] = await Promise.all([
    api("overview"),
    api("servers"),
    api("tasks?limit=6"),
  ]);
  stats.value = s;
  zone.value = s.timezone;
  servers.value = list;
  tasks.value = t;
});
const schedule = computed(() =>
  servers.value
    .filter((x) => x.form.automatic && x.form.enabled && x.cycle.next)
    .sort((a, b) => a.cycle.next - b.cycle.next)
    .slice(0, 5),
);
const cards = computed(() =>
  stats.value
    ? [
        [
          Server,
          "服务器总数",
          stats.value.servers,
          stats.value.healthy + " 台连接正常",
        ],
        [Clock3, "即将到期", stats.value.expiring, "按服务器提前天数计算"],
        [CircleCheck, "今日成功", stats.value.success, "已完成的播放任务"],
        [TriangleAlert, "今日失败", stats.value.failed, "重试耗尽的任务"],
      ]
    : [],
);
</script>
<template>
  <div class="heading">
    <div><h1>运行概览</h1></div>
    <button class="primary" @click="emit('create')">
      <Plus :size="17" />添加服务器
    </button>
  </div>
  <template v-if="stats"
    ><div class="metrics">
      <section
        v-for="[icon, label, value, detail] in cards"
        :key="String(label)"
        class="metric"
      >
        <div>
          <span>{{ label }}</span
          ><component :is="icon" :size="18" />
        </div>
        <strong>{{ value }}</strong
        ><small>{{ detail }}</small>
      </section>
    </div>
    <div class="overview-grid">
      <section class="panel">
        <div class="panel-title">
          <h2><CalendarDays />执行计划</h2>
          <button class="textbtn" @click="emit('go', 'servers')">
            服务器 <ArrowUpRight :size="15" />
          </button>
        </div>
        <div v-if="!schedule.length" class="empty">
          <CalendarDays />
          <h3>暂无执行计划</h3>
          <p>启用服务器的自动任务后，下次执行时间会显示在这里。</p>
        </div>
        <div v-for="s in schedule" :key="s.id" class="row">
          <b>{{ s.form.name }}</b
          ><span>{{ date(s.cycle.next, true) }}</span>
        </div>
      </section>
      <section class="panel dark">
        <div class="panel-title">
          <h2><Activity />系统状态</h2>
        </div>
        <div class="row">
          <span><Radio />请求头采集</span
          ><b>{{ stats.system.capture_on ? "监听中" : "已停用" }}</b>
        </div>
        <div class="row">
          <span><Activity />Bark 通知</span
          ><b>{{ stats.system.bark_on ? "已启用" : "已停用" }}</b>
        </div>
        <div class="row">
          <span><Layers />请求头配置档</span
          ><b>{{ stats.system.profile_count }} 份</b>
        </div>
        <div class="row">
          <span><Database />数据库 / 内存</span
          ><b
            >{{ size(stats.system.database_bytes) }} /
            {{ size(stats.system.rss_bytes) }}</b
          >
        </div>
      </section>
    </div>
    <section
      v-if="servers.some((s) => s.cycle.status === '正在执行')"
      class="panel"
    >
      <h2><Activity />当前播放</h2>
      <div
        v-for="s in servers.filter((s) => s.cycle.status === '正在执行')"
        :key="s.id"
        class="row"
      >
        <b>{{ s.form.name }}</b
        ><span
          >{{ Math.floor(s.cycle.seconds) }} /
          {{ s.form.target_minutes * 60 }} 秒</span
        >
      </div>
    </section>
    <section class="panel">
      <div class="panel-title">
        <h2><Activity />最近任务</h2>
        <button class="textbtn" @click="emit('go', 'tasks')">
          全部任务 <ArrowUpRight :size="15" />
        </button>
      </div>
      <div v-if="!tasks.length" class="empty compact">暂无播放记录</div>
      <div v-for="t in tasks" :key="t.id" class="row">
        <b>{{ t.server_name }}</b
        ><span
          >{{ t.stage }} · {{ Math.floor(t.seconds) }} 秒 ·
          {{ date(t.created, true) }}</span
        >
      </div>
    </section></template
  >
</template>
